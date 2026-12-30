import decimal
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

import aiohttp

from x10.errors import ApiError, ValidationError
from x10.models.cctp import (
    CctpAssetInfoModel,
    CctpChainInfoModel,
    CctpDepositQuoteModel,
    CctpDepositRouteModel,
    CctpInfoModel,
    CctpProtocol,
    CctpTransferSpeed,
    CctpWithdrawalFeeModel,
    IrisMessageState,
    IrisMessageStatusModel,
)
from x10.utils.string import is_hex_string

ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"
ARC_CHAIN_CODE = "ARC"
STARKNET_CHAIN_CODE = "STRK"
ARC_NATIVE_USDC_DECIMALS = 18
DEFAULT_QUOTE_TTL_MS = 120_000

CCTP_FAST_TRANSFER_CHAINS = frozenset({"ETH", "ARB", "BASE"})
FREE_WITHDRAWAL_ASSET_SYMBOLS = frozenset({"XTENSPOT"})
PRE_FINALITY_FALLBACK_ERROR_CODES = frozenset(
    {
        "PRE_FINALITY_UNAVAILABLE",
        "PRE_FINALITY_INSUFFICIENT_ALLOWANCE",
        "FX_SYMBOL_NOT_CONFIGURED",
    }
)


@dataclass(frozen=True)
class _IrisQuoteResult:
    ok: bool
    data: Optional[dict[str, Any]] = None
    error_code: Optional[str] = None
    message: str = ""


def supports_fast_deposit(chain: str) -> bool:
    return chain.upper() in CCTP_FAST_TRANSFER_CHAINS


def get_default_deposit_speed(chain: str) -> CctpTransferSpeed:
    return CctpTransferSpeed.FAST if supports_fast_deposit(chain) else CctpTransferSpeed.STANDARD


def to_token_units(amount: Decimal, decimals: int) -> int:
    if not amount.is_finite() or amount <= 0:
        raise ValidationError("Amount must be greater than zero")

    scale = Decimal(10) ** decimals
    with decimal.localcontext() as ctx:
        ctx.traps[decimal.Inexact] = True
        try:
            scaled = amount * scale
            units = int(scaled.to_integral_exact())
        except (InvalidOperation, decimal.Inexact) as exc:
            raise ValidationError(f"Amount {amount} exceeds token precision ({decimals} decimals)") from exc

    if units <= 0:
        raise ValidationError("Amount must be greater than zero")

    return units


def find_deposit_route(
    cctp_info: CctpInfoModel,
    *,
    chain: str,
    asset_symbol: str,
) -> tuple[CctpAssetInfoModel, CctpDepositRouteModel]:
    normalized_chain = chain.upper()
    if normalized_chain == STARKNET_CHAIN_CODE:
        raise ValidationError("Starknet deposits are not supported; only EVM CCTP chains are supported")

    if not cctp_info.deposit_receiver:
        raise ValidationError("Direct CCTP deposits are not enabled on this environment")

    asset = next((item for item in cctp_info.assets if item.symbol == asset_symbol), None)
    if asset is None:
        supported = ", ".join(item.symbol for item in cctp_info.assets) or "none"
        raise ValidationError(f"Asset {asset_symbol} is not supported for CCTP deposits (supported: {supported})")

    route = next((item for item in asset.deposit_routes if item.chain.upper() == normalized_chain), None)
    if route is None:
        supported_chains = ", ".join(item.chain for item in asset.deposit_routes) or "none"
        raise ValidationError(
            f"Deposit route for {asset_symbol} on {normalized_chain} is not supported "
            f"(supported chains: {supported_chains})"
        )

    return asset, route


def find_withdrawal_route(
    cctp_info: CctpInfoModel,
    *,
    chain: str,
    asset_symbol: str,
) -> tuple[CctpAssetInfoModel, Optional[CctpChainInfoModel]]:
    normalized_chain = chain.upper()
    if normalized_chain == STARKNET_CHAIN_CODE:
        raise ValidationError(
            "Starknet withdrawals are not supported; only EVM wallets and CCTP/Arc chains are supported"
        )

    asset = next((item for item in cctp_info.assets if item.symbol == asset_symbol), None)
    if asset is None:
        supported = ", ".join(item.symbol for item in cctp_info.assets) or "none"
        raise ValidationError(f"Asset {asset_symbol} is not supported for CCTP withdrawals (supported: {supported})")

    allowed_chains = [c.upper() for c in asset.withdrawal_routes.chains]
    if normalized_chain not in allowed_chains:
        supported_chains = ", ".join(asset.withdrawal_routes.chains) or "none"
        raise ValidationError(
            f"Withdrawal route for {asset_symbol} to {normalized_chain} is not supported "
            f"(supported chains: {supported_chains})"
        )

    if normalized_chain == ARC_CHAIN_CODE:
        return asset, None

    destination_chain = next(
        (
            item
            for item in cctp_info.chains
            if item.chain.upper() == normalized_chain and item.domain_id != cctp_info.arc_domain
        ),
        None,
    )
    if destination_chain is None:
        raise ValidationError(f"CCTP destination chain metadata not found for {normalized_chain}")

    return asset, destination_chain


def _parse_expiry_ms(expiry: Any) -> int:
    if isinstance(expiry, dict):
        epoch_seconds = expiry.get("blockEstimatedAt")
        if epoch_seconds is None:
            epoch_seconds = expiry.get("timestamp")
        if isinstance(epoch_seconds, (int, float)) and not isinstance(epoch_seconds, bool):
            return int(epoch_seconds * 1000)

    return int(time.time() * 1000) + DEFAULT_QUOTE_TTL_MS


def _parse_fee_token_usd(data: dict[str, Any]) -> Optional[Decimal]:
    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        return None
    exchange_rates = metadata.get("exchangeRates")
    if not isinstance(exchange_rates, dict):
        return None
    fee_token_usd = exchange_rates.get("feeTokenUsd")
    if not isinstance(fee_token_usd, str):
        return None
    try:
        return Decimal(fee_token_usd)
    except InvalidOperation:
        return None


def _validate_iris_quote_payload(payload: Any) -> Optional[dict[str, Any]]:
    if not isinstance(payload, dict):
        return None

    signed_quote = payload.get("signedQuote")
    fee_total_amount = payload.get("feeTotalAmount")
    fee_token = payload.get("feeToken")

    if not isinstance(signed_quote, str) or not is_hex_string(signed_quote):
        return None
    if not isinstance(fee_total_amount, str) or not fee_total_amount.isdigit():
        return None
    if not isinstance(fee_token, str) or not is_hex_string(fee_token):
        return None

    return payload


async def _post_iris_quote(
    session: aiohttp.ClientSession,
    url: str,
    body: dict[str, Any],
) -> _IrisQuoteResult:
    async with session.post(url, json=body, headers={"Content-Type": "application/json"}) as response:
        payload: Any = None
        try:
            payload = await response.json(content_type=None)
        except Exception:
            payload = None

        if response.status < 200 or response.status >= 300:
            error_code = payload.get("errorCode") if isinstance(payload, dict) else None
            message = None
            if isinstance(payload, dict):
                message = payload.get("error") or payload.get("message")
            return _IrisQuoteResult(
                ok=False,
                error_code=error_code if isinstance(error_code, str) else None,
                message=str(message) if message else f"Circle Iris HTTP {response.status}",
            )

        validated = _validate_iris_quote_payload(payload)
        if validated is None:
            return _IrisQuoteResult(
                ok=False,
                message="Unexpected response format from Circle Iris quote API",
            )

        return _IrisQuoteResult(ok=True, data=validated)


async def _request_usdc_quote_once(
    session: aiohttp.ClientSession,
    *,
    url: str,
    amount_units: int,
    fee_token: str,
    hook_data: str,
    include_pre_finality: bool,
) -> tuple[_IrisQuoteResult, bool]:
    forward_req: dict[str, Any] = {"type": "FORWARD", "params": {"hookData": hook_data}}
    requests: list[dict[str, Any]] = [forward_req, {"type": "PRE_FINALITY"}] if include_pre_finality else [forward_req]

    result = await _post_iris_quote(
        session,
        url,
        {
            "amount": str(amount_units),
            "feeToken": fee_token,
            "requests": requests,
        },
    )

    if (
        not result.ok
        and include_pre_finality
        and result.error_code is not None
        and result.error_code in PRE_FINALITY_FALLBACK_ERROR_CODES
    ):
        fallback = await _post_iris_quote(
            session,
            url,
            {
                "amount": str(amount_units),
                "feeToken": fee_token,
                "requests": [forward_req],
            },
        )
        return fallback, False

    return result, include_pre_finality


async def fetch_cctp_deposit_quote(
    session: aiohttp.ClientSession,
    *,
    cctp_info: CctpInfoModel,
    asset: CctpAssetInfoModel,
    route: CctpDepositRouteModel,
    amount: Decimal,
    hook_data: str,
    transfer_speed: Optional[CctpTransferSpeed] = None,
) -> CctpDepositQuoteModel:
    if not cctp_info.deposit_receiver:
        raise ValidationError("Direct CCTP deposits are not enabled (deposit_receiver is missing)")

    entered_amount_units = to_token_units(amount, asset.decimals)
    resolved_speed = transfer_speed if transfer_speed is not None else get_default_deposit_speed(route.chain)
    request_pre_finality = resolved_speed == CctpTransferSpeed.FAST and supports_fast_deposit(route.chain)
    base_url = cctp_info.iris_base_url.rstrip("/")

    if asset.protocol == CctpProtocol.CCTP_V2:
        url = f"{base_url}/v2/quote/burn/usdc/{route.domain_id}/{cctp_info.arc_domain}"
        first_result, first_pre_finality = await _request_usdc_quote_once(
            session,
            url=url,
            amount_units=entered_amount_units,
            fee_token=route.token_address,
            hook_data=hook_data,
            include_pre_finality=request_pre_finality,
        )
        if not first_result.ok or first_result.data is None:
            raise ApiError(f"Circle Iris quote error: {first_result.message}")

        first_fee_units = int(first_result.data["feeTotalAmount"])
        burn_amount_units = entered_amount_units - first_fee_units
        if burn_amount_units <= 0:
            raise ValidationError("Deposit amount is too small to cover the CCTP bridge fee")

        second_result, second_pre_finality = await _request_usdc_quote_once(
            session,
            url=url,
            amount_units=burn_amount_units,
            fee_token=route.token_address,
            hook_data=hook_data,
            include_pre_finality=first_pre_finality,
        )
        if not second_result.ok or second_result.data is None:
            raise ApiError(f"Circle Iris quote error: {second_result.message}")

        final_data = second_result.data
        final_pre_finality = second_pre_finality
        final_fee_units = int(final_data["feeTotalAmount"])
        approval_required_units = burn_amount_units + final_fee_units

        if approval_required_units > entered_amount_units:
            burn_amount_units = entered_amount_units - final_fee_units
            if burn_amount_units <= 0:
                raise ValidationError("Deposit amount is too small to cover the CCTP bridge fee")

            third_result, third_pre_finality = await _request_usdc_quote_once(
                session,
                url=url,
                amount_units=burn_amount_units,
                fee_token=route.token_address,
                hook_data=hook_data,
                include_pre_finality=final_pre_finality,
            )
            if not third_result.ok or third_result.data is None:
                raise ApiError(f"Circle Iris quote error: {third_result.message}")

            final_data = third_result.data
            final_pre_finality = third_pre_finality
            final_fee_units = int(final_data["feeTotalAmount"])
            approval_required_units = burn_amount_units + final_fee_units
            if approval_required_units > entered_amount_units:
                raise ValidationError("CCTP quote fee increased above requested deposit amount")

        return CctpDepositQuoteModel(
            protocol=CctpProtocol.CCTP_V2,
            chain=route.chain,
            evm_chain_id=route.evm_chain_id,
            source_domain=route.domain_id,
            destination_domain=cctp_info.arc_domain,
            token_address=route.token_address,
            spender_address=route.spender_address,
            signed_quote=final_data["signedQuote"],
            fee_total_units=final_fee_units,
            fee_token=final_data["feeToken"],
            fee_token_usd=_parse_fee_token_usd(final_data),
            burn_amount_units=burn_amount_units,
            receive_amount_units=burn_amount_units,
            approval_required_units=approval_required_units,
            native_fee_value=0,
            transfer_speed=resolved_speed,
            pre_finality=final_pre_finality,
            expires_at_ms=_parse_expiry_ms(final_data.get("expiry")),
            hook_data=hook_data,
        )

    if not asset.token_id:
        raise ValidationError(f"Missing CCTPx token_id for {asset.symbol}")

    url = f"{base_url}/v2/quote/cctpx/{asset.token_id}/{route.domain_id}/{cctp_info.arc_domain}"
    forward_req: dict[str, Any] = {
        "type": "FORWARD",
        "params": {
            "msgType": "TransferMessage",
            "destinationAddress": cctp_info.deposit_receiver,
            "autoExecuteHookData": False,
            "hookData": hook_data,
        },
    }
    requests: list[dict[str, Any]] = [{"type": "PRE_FINALITY"}, forward_req] if request_pre_finality else [forward_req]
    response = await _post_iris_quote(
        session,
        url,
        {
            "amount": str(entered_amount_units),
            "feeToken": ZERO_ADDRESS,
            "requests": requests,
        },
    )
    pre_finality = request_pre_finality

    if (
        not response.ok
        and request_pre_finality
        and response.error_code is not None
        and response.error_code in PRE_FINALITY_FALLBACK_ERROR_CODES
    ):
        response = await _post_iris_quote(
            session,
            url,
            {
                "amount": str(entered_amount_units),
                "feeToken": ZERO_ADDRESS,
                "requests": [forward_req],
            },
        )
        pre_finality = False

    if not response.ok or response.data is None:
        raise ApiError(f"Circle Iris quote error: {response.message}")

    fee_total_units = int(response.data["feeTotalAmount"])

    return CctpDepositQuoteModel(
        protocol=CctpProtocol.CCTPX,
        chain=route.chain,
        evm_chain_id=route.evm_chain_id,
        source_domain=route.domain_id,
        destination_domain=cctp_info.arc_domain,
        token_address=route.token_address,
        spender_address=route.spender_address,
        signed_quote=response.data["signedQuote"],
        fee_total_units=fee_total_units,
        fee_token=response.data["feeToken"],
        fee_token_usd=_parse_fee_token_usd(response.data),
        burn_amount_units=entered_amount_units,
        receive_amount_units=entered_amount_units,
        approval_required_units=entered_amount_units,
        native_fee_value=fee_total_units,
        transfer_speed=resolved_speed,
        pre_finality=pre_finality,
        expires_at_ms=_parse_expiry_ms(response.data.get("expiry")),
        hook_data=hook_data,
    )


async def fetch_cctp_withdrawal_fee(
    session: aiohttp.ClientSession,
    *,
    cctp_info: CctpInfoModel,
    chain: str,
    asset_symbol: str,
    recipient: Optional[str] = None,
) -> CctpWithdrawalFeeModel:
    asset, destination_chain = find_withdrawal_route(cctp_info, chain=chain, asset_symbol=asset_symbol)
    normalized_chain = chain.upper()

    if destination_chain is None or asset.symbol in FREE_WITHDRAWAL_ASSET_SYMBOLS:
        return CctpWithdrawalFeeModel(
            chain=normalized_chain,
            asset_symbol=asset.symbol,
            protocol=asset.protocol,
            fee_usd=Decimal("0"),
            fee_wei=0,
        )

    base_url = cctp_info.iris_base_url.rstrip("/")

    if asset.protocol == CctpProtocol.CCTP_V2:
        url = f"{base_url}/v2/quote/burn/usdc/{cctp_info.arc_domain}/{destination_chain.domain_id}"
        response = await _post_iris_quote(
            session,
            url,
            {
                "amount": "1",
                "requests": [{"type": "FORWARD"}],
            },
        )
    else:
        if not asset.token_id:
            raise ValidationError(f"Missing CCTPx token_id for {asset.symbol}")
        url = f"{base_url}/v2/quote/cctpx/{asset.token_id}/{cctp_info.arc_domain}/{destination_chain.domain_id}"
        response = await _post_iris_quote(
            session,
            url,
            {
                "amount": "1",
                "requests": [
                    {
                        "type": "FORWARD",
                        "params": {
                            "msgType": "TransferMessage",
                            "destinationAddress": recipient or ZERO_ADDRESS,
                        },
                    }
                ],
            },
        )

    if not response.ok or response.data is None:
        raise ApiError(f"Circle Iris withdrawal fee quote error: {response.message}")

    if response.data["feeToken"].lower() != ZERO_ADDRESS:
        raise ApiError(f"Unexpected withdrawal fee token from Circle Iris: {response.data['feeToken']}")

    fee_wei = int(response.data["feeTotalAmount"])
    fee_usd = Decimal(fee_wei) / (Decimal(10) ** ARC_NATIVE_USDC_DECIMALS)

    return CctpWithdrawalFeeModel(
        chain=normalized_chain,
        asset_symbol=asset.symbol,
        protocol=asset.protocol,
        fee_usd=fee_usd,
        fee_wei=fee_wei,
    )


async def fetch_iris_message_status(
    session: aiohttp.ClientSession,
    *,
    iris_base_url: str,
    source_domain: int,
    tx_hash: str,
) -> IrisMessageStatusModel:
    base_url = iris_base_url.rstrip("/")
    url = f"{base_url}/v2/messages/{source_domain}"

    async with session.get(url, params={"transactionHash": tx_hash}) as response:
        if response.status == 404:
            return IrisMessageStatusModel(state=IrisMessageState.PENDING)

        if response.status < 200 or response.status >= 300:
            raise ApiError(f"Circle Iris messages HTTP {response.status}")

        payload: Any = await response.json(content_type=None)

    messages = payload.get("messages") if isinstance(payload, dict) else None
    msg = messages[0] if isinstance(messages, list) and len(messages) > 0 and isinstance(messages[0], dict) else None
    if msg is None:
        return IrisMessageStatusModel(state=IrisMessageState.PENDING)

    raw_forward_state = msg.get("forwardState")
    forward_state = raw_forward_state.upper() if isinstance(raw_forward_state, str) else None

    if forward_state in {"FAILED", "PERMANENTLY_FAILED"}:
        return IrisMessageStatusModel(state=IrisMessageState.FAILED, forward_state=forward_state)

    if forward_state == "SUCCEEDED":
        return IrisMessageStatusModel(state=IrisMessageState.COMPLETE, forward_state=forward_state)

    return IrisMessageStatusModel(state=IrisMessageState.PENDING, forward_state=forward_state)
