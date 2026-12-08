from eth_abi import encode as abi_encode
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from x10.cctp.hook_data import address_to_bytes32
from x10.errors import ValidationError
from x10.models.cctp import (
    CctpAssetInfoModel,
    CctpDepositQuoteModel,
    CctpDepositRouteModel,
    CctpDepositTransactionsModel,
    CctpInfoModel,
    CctpProtocol,
    EvmTransactionCallModel,
)

CCTPX_FAST_FINALITY = 1000
CCTPX_STANDARD_FINALITY = 2000

ZERO_BYTES32 = b"\x00" * 32

ERC20_APPROVE_SELECTOR = function_signature_to_4byte_selector("approve(address,uint256)")
ERC20_ALLOWANCE_SELECTOR = function_signature_to_4byte_selector("allowance(address,address)")
DEPOSIT_FOR_BURN_WITH_HOOK_AND_FEES_SELECTOR = function_signature_to_4byte_selector(
    "depositForBurnWithHookAndFees(uint256,uint32,bytes32,address,bytes32,bytes,(bytes,address))"
)
CROSS_CHAIN_TRANSFER_SELECTOR = function_signature_to_4byte_selector(
    "crossChainTransfer(bytes32,uint256,uint32,bytes,bytes32,uint32,(bytes,address),bool,bytes)"
)


def _hex_to_bytes(value: str, *, field_name: str) -> bytes:
    if not value.startswith("0x"):
        raise ValidationError(f"{field_name} must be a 0x-prefixed hex string")
    try:
        return bytes.fromhex(value[2:])
    except ValueError as exc:
        raise ValidationError(f"Invalid hex string for {field_name}: {value}") from exc


def _checksum_address(address: str) -> str:
    try:
        return to_checksum_address(address)
    except ValueError as exc:
        raise ValidationError(f"Invalid EVM address: {address}") from exc


def encode_erc20_approve(spender: str, amount: int) -> str:
    if amount < 0:
        raise ValidationError("Approval amount must be non-negative")
    encoded = abi_encode(["address", "uint256"], [_checksum_address(spender), amount])
    return "0x" + (ERC20_APPROVE_SELECTOR + encoded).hex()


def encode_erc20_allowance(owner: str, spender: str) -> str:
    encoded = abi_encode(["address", "address"], [_checksum_address(owner), _checksum_address(spender)])
    return "0x" + (ERC20_ALLOWANCE_SELECTOR + encoded).hex()


def encode_deposit_for_burn_with_hook_and_fees(
    *,
    amount: int,
    destination_domain: int,
    mint_recipient: str,
    burn_token: str,
    hook_data: str,
    signed_quote: str,
    refund_address: str,
) -> str:
    encoded = abi_encode(
        ["uint256", "uint32", "bytes32", "address", "bytes32", "bytes", "(bytes,address)"],
        [
            amount,
            destination_domain,
            address_to_bytes32(mint_recipient),
            _checksum_address(burn_token),
            ZERO_BYTES32,
            _hex_to_bytes(hook_data, field_name="hook_data"),
            (_hex_to_bytes(signed_quote, field_name="signed_quote"), _checksum_address(refund_address)),
        ],
    )
    return "0x" + (DEPOSIT_FOR_BURN_WITH_HOOK_AND_FEES_SELECTOR + encoded).hex()


def encode_cross_chain_transfer(
    *,
    token_id: str,
    amount: int,
    destination_domain: int,
    destination_address: str,
    min_finality_threshold: int,
    signed_quote: str,
    refund_address: str,
    hook_data: str,
    auto_execute_hook_data: bool = False,
) -> str:
    token_id_bytes = _hex_to_bytes(token_id, field_name="token_id")
    if len(token_id_bytes) != 32:
        raise ValidationError(f"token_id must be 32 bytes, got {len(token_id_bytes)}")

    destination_address_bytes = bytes.fromhex(_checksum_address(destination_address)[2:])

    encoded = abi_encode(
        ["bytes32", "uint256", "uint32", "bytes", "bytes32", "uint32", "(bytes,address)", "bool", "bytes"],
        [
            token_id_bytes,
            amount,
            destination_domain,
            destination_address_bytes,
            ZERO_BYTES32,
            min_finality_threshold,
            (_hex_to_bytes(signed_quote, field_name="signed_quote"), _checksum_address(refund_address)),
            auto_execute_hook_data,
            _hex_to_bytes(hook_data, field_name="hook_data"),
        ],
    )
    return "0x" + (CROSS_CHAIN_TRANSFER_SELECTOR + encoded).hex()


def build_cctp_deposit_transactions(
    *,
    cctp_info: CctpInfoModel,
    asset: CctpAssetInfoModel,
    route: CctpDepositRouteModel,
    quote: CctpDepositQuoteModel,
    refund_address: str,
    approval_amount_units: int | None = None,
) -> CctpDepositTransactionsModel:
    if not cctp_info.deposit_receiver:
        raise ValidationError("Direct CCTP deposits are not enabled (deposit_receiver is missing)")

    approval_units = quote.approval_required_units if approval_amount_units is None else approval_amount_units
    if approval_units < quote.approval_required_units:
        raise ValidationError(
            f"approval_amount_units ({approval_units}) is less than required ({quote.approval_required_units})"
        )

    approve_tx = EvmTransactionCallModel(
        chain_id=route.evm_chain_id,
        to=_checksum_address(route.token_address),
        data=encode_erc20_approve(route.spender_address, approval_units),
        value=0,
    )

    if asset.protocol == CctpProtocol.CCTP_V2:
        deposit_tx = EvmTransactionCallModel(
            chain_id=route.evm_chain_id,
            to=_checksum_address(cctp_info.token_messenger_with_fees),
            data=encode_deposit_for_burn_with_hook_and_fees(
                amount=quote.burn_amount_units,
                destination_domain=cctp_info.arc_domain,
                mint_recipient=cctp_info.deposit_receiver,
                burn_token=route.token_address,
                hook_data=quote.hook_data,
                signed_quote=quote.signed_quote,
                refund_address=refund_address,
            ),
            value=quote.native_fee_value,
        )
    else:
        if not asset.token_id:
            raise ValidationError(f"Missing CCTPx token_id for {asset.symbol}")

        deposit_tx = EvmTransactionCallModel(
            chain_id=route.evm_chain_id,
            to=_checksum_address(cctp_info.cross_chain_token_service),
            data=encode_cross_chain_transfer(
                token_id=asset.token_id,
                amount=quote.burn_amount_units,
                destination_domain=cctp_info.arc_domain,
                destination_address=cctp_info.deposit_receiver,
                min_finality_threshold=CCTPX_FAST_FINALITY if quote.pre_finality else CCTPX_STANDARD_FINALITY,
                signed_quote=quote.signed_quote,
                refund_address=refund_address,
                hook_data=quote.hook_data,
                auto_execute_hook_data=False,
            ),
            value=quote.native_fee_value,
        )

    return CctpDepositTransactionsModel(
        quote=quote,
        approve_tx=approve_tx,
        deposit_tx=deposit_tx,
    )
