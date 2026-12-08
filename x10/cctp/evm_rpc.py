import asyncio
import inspect
import time
from typing import Any, Awaitable, Callable

import aiohttp
from eth_utils import to_checksum_address

from x10.cctp.calldata import encode_erc20_allowance
from x10.errors import ApiError, SdkError, ValidationError
from x10.models.cctp import EvmTransactionCallModel

SignTransactionCallback = Callable[[dict[str, Any]], bytes | Awaitable[bytes]]

GAS_LIMIT_MULTIPLIER_NUM = 12
GAS_LIMIT_MULTIPLIER_DEN = 10
DEFAULT_PRIORITY_FEE_WEI = 1_000_000_000


async def rpc_call(
    session: aiohttp.ClientSession,
    rpc_url: str,
    method: str,
    params: list[Any],
) -> Any:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params,
    }
    async with session.post(rpc_url, json=payload, headers={"Content-Type": "application/json"}) as response:
        if response.status < 200 or response.status >= 300:
            text = await response.text()
            raise ApiError(f"EVM RPC {method} HTTP {response.status}: {text}")

        body: Any = await response.json(content_type=None)

    if not isinstance(body, dict):
        raise ApiError(f"Unexpected JSON-RPC response for {method}")

    if "error" in body and body["error"] is not None:
        raise ApiError(f"EVM RPC {method} error: {body['error']}")

    return body.get("result")


async def get_erc20_allowance(
    session: aiohttp.ClientSession,
    rpc_url: str,
    *,
    token_address: str,
    owner: str,
    spender: str,
) -> int:
    data = encode_erc20_allowance(owner, spender)
    result = await rpc_call(
        session,
        rpc_url,
        "eth_call",
        [{"to": to_checksum_address(token_address), "data": data}, "latest"],
    )
    if not isinstance(result, str) or not result.startswith("0x"):
        raise ApiError(f"Unexpected allowance response: {result!r}")

    return int(result, 16) if result != "0x" else 0


async def wait_for_transaction_receipt(
    session: aiohttp.ClientSession,
    rpc_url: str,
    tx_hash: str,
    *,
    timeout_seconds: float = 180.0,
    poll_interval_seconds: float = 2.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while True:
        receipt = await rpc_call(session, rpc_url, "eth_getTransactionReceipt", [tx_hash])
        if isinstance(receipt, dict):
            status = receipt.get("status")
            if isinstance(status, str) and int(status, 16) == 0:
                raise SdkError(f"EVM transaction reverted: {tx_hash}")
            return receipt

        if time.monotonic() >= deadline:
            raise SdkError(f"Timed out waiting for EVM transaction receipt: {tx_hash}")

        await asyncio.sleep(poll_interval_seconds)


async def _build_fee_fields(session: aiohttp.ClientSession, rpc_url: str) -> dict[str, int]:
    latest_block = await rpc_call(session, rpc_url, "eth_getBlockByNumber", ["latest", False])
    base_fee_hex = latest_block.get("baseFeePerGas") if isinstance(latest_block, dict) else None

    if isinstance(base_fee_hex, str) and base_fee_hex.startswith("0x"):
        base_fee = int(base_fee_hex, 16)
        try:
            priority_hex = await rpc_call(session, rpc_url, "eth_maxPriorityFeePerGas", [])
            priority_fee = int(priority_hex, 16) if isinstance(priority_hex, str) else DEFAULT_PRIORITY_FEE_WEI
        except ApiError:
            priority_fee = DEFAULT_PRIORITY_FEE_WEI

        return {
            "maxPriorityFeePerGas": priority_fee,
            "maxFeePerGas": base_fee * 2 + priority_fee,
        }

    gas_price_hex = await rpc_call(session, rpc_url, "eth_gasPrice", [])
    if not isinstance(gas_price_hex, str) or not gas_price_hex.startswith("0x"):
        raise ApiError(f"Unexpected eth_gasPrice response: {gas_price_hex!r}")

    return {"gasPrice": int(gas_price_hex, 16)}


async def send_evm_transaction(
    session: aiohttp.ClientSession,
    rpc_url: str,
    tx_call: EvmTransactionCallModel,
    *,
    account_address: str,
    sign_transaction: SignTransactionCallback,
    wait_for_receipt: bool = True,
    receipt_timeout_seconds: float = 180.0,
    poll_interval_seconds: float = 2.0,
) -> str:
    sender = to_checksum_address(account_address)
    target = to_checksum_address(tx_call.to)

    chain_id_hex = await rpc_call(session, rpc_url, "eth_chainId", [])
    if not isinstance(chain_id_hex, str) or not chain_id_hex.startswith("0x"):
        raise ApiError(f"Unexpected eth_chainId response: {chain_id_hex!r}")

    rpc_chain_id = int(chain_id_hex, 16)
    if rpc_chain_id != tx_call.chain_id:
        raise ValidationError(f"RPC chainId ({rpc_chain_id}) does not match transaction chainId ({tx_call.chain_id})")

    nonce_hex = await rpc_call(session, rpc_url, "eth_getTransactionCount", [sender, "pending"])
    if not isinstance(nonce_hex, str) or not nonce_hex.startswith("0x"):
        raise ApiError(f"Unexpected eth_getTransactionCount response: {nonce_hex!r}")
    nonce = int(nonce_hex, 16)

    gas_hex = await rpc_call(
        session,
        rpc_url,
        "eth_estimateGas",
        [
            {
                "from": sender,
                "to": target,
                "data": tx_call.data,
                "value": hex(tx_call.value),
            }
        ],
    )
    if not isinstance(gas_hex, str) or not gas_hex.startswith("0x"):
        raise ApiError(f"Unexpected eth_estimateGas response: {gas_hex!r}")
    estimated_gas = int(gas_hex, 16)
    gas_limit = (estimated_gas * GAS_LIMIT_MULTIPLIER_NUM) // GAS_LIMIT_MULTIPLIER_DEN

    fee_fields = await _build_fee_fields(session, rpc_url)

    tx_dict: dict[str, Any] = {
        "chainId": tx_call.chain_id,
        "nonce": nonce,
        "to": target,
        "value": tx_call.value,
        "data": tx_call.data,
        "gas": gas_limit,
        **fee_fields,
    }

    signed = sign_transaction(tx_dict)
    raw_tx = await signed if inspect.isawaitable(signed) else signed
    raw_tx_hex = "0x" + bytes(raw_tx).hex()

    tx_hash = await rpc_call(session, rpc_url, "eth_sendRawTransaction", [raw_tx_hex])
    if not isinstance(tx_hash, str) or not tx_hash.startswith("0x"):
        raise ApiError(f"Unexpected eth_sendRawTransaction response: {tx_hash!r}")

    if wait_for_receipt:
        await wait_for_transaction_receipt(
            session,
            rpc_url,
            tx_hash,
            timeout_seconds=receipt_timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )

    return tx_hash
