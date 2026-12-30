import dataclasses
from decimal import Decimal
from typing import Any

import pytest
from aiohttp import web
from eth_account import Account
from hamcrest import assert_that, equal_to, none

from tests.fixtures.asset import get_asset_usd
from tests.fixtures.cctp import create_cctp_info
from x10.cctp.calldata import ERC20_APPROVE_SELECTOR
from x10.cctp.iris_client import ZERO_ADDRESS
from x10.config import TESTNET_CONFIG
from x10.errors import SdkError, ValidationError
from x10.models.account import AccountModel
from x10.models.cctp import CctpInfoModel, CctpTransferSpeed, IrisMessageState
from x10.models.client import ClientModel
from x10.models.http import ResponseStatus
from x10.utils.http import WrappedApiResponseModel

BRIDGE_STARKNET_ADDRESS = "0x0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
MOCK_SIGNED_QUOTE = "0xdeadbeef"


def _wrap_json(model_or_value: Any) -> str:
    if hasattr(model_or_value, "to_api_request_json"):
        data = model_or_value.to_api_request_json()
    else:
        data = model_or_value
    return WrappedApiResponseModel[Any](status=ResponseStatus.OK, data=data).model_dump_json(by_alias=True)


def _serve_json(model_or_value: Any):
    async def handler(_request: web.Request) -> web.StreamResponse:
        return web.Response(text=_wrap_json(model_or_value))

    return handler


@pytest.mark.asyncio
async def test_info_get_cctp_info(aiohttp_server):
    from x10.clients.rest import RestApiClient

    cctp_info = create_cctp_info()
    app = web.Application()
    app.router.add_get("/info/cctp", _serve_json(cctp_info))
    server = await aiohttp_server(app)

    url = f"http://{server.host}:{server.port}"
    config = dataclasses.replace(
        TESTNET_CONFIG, endpoints=dataclasses.replace(TESTNET_CONFIG.endpoints, api_base_url=url)
    )

    async with RestApiClient(config=config) as client:
        response = await client.info.get_cctp_info()

    assert_that(response.status, equal_to("OK"))
    assert_that(response.data, equal_to(CctpInfoModel.model_validate(cctp_info.to_api_request_json())))


@pytest.mark.asyncio
async def test_withdraw_cctp_evm_wallet(aiohttp_server, create_trading_account):
    from x10.clients.rest import RestApiClient

    eth_wallet = Account.create()
    captured_payload: dict[str, Any] = {}
    cctp_info = create_cctp_info()
    client_model = ClientModel(id=10, evm_wallet_address=eth_wallet.address)
    account_model = AccountModel(
        id=42,
        description="main",
        account_index=0,
        status="ACTIVE",
        l2_key="0x123",
        l2_vault=500001,
        bridge_starknet_address=BRIDGE_STARKNET_ADDRESS,
    )

    async def handle_withdrawal(request: web.Request) -> web.StreamResponse:
        captured_payload.update(await request.json())
        return web.Response(text=_wrap_json(987654))

    app = web.Application()
    app.router.add_get("/info/cctp", _serve_json(cctp_info))
    app.router.add_get("/user/client/info", _serve_json(client_model))
    app.router.add_get("/user/account/info", _serve_json(account_model))
    app.router.add_post("/user/withdrawal", handle_withdrawal)
    server = await aiohttp_server(app)

    url = f"http://{server.host}:{server.port}"
    config = dataclasses.replace(
        TESTNET_CONFIG, endpoints=dataclasses.replace(TESTNET_CONFIG.endpoints, api_base_url=url)
    )

    async with RestApiClient(config=config, stark_account=create_trading_account()) as rest_client:
        response = await rest_client.account.withdraw(
            amount=Decimal("25"),
            asset=get_asset_usd(),
            chain_id="arb",
            nonce=777,
        )

    assert_that(response.data, equal_to(987654))
    assert_that(captured_payload["accountId"], equal_to(42))
    assert_that(captured_payload["chainId"], equal_to("ARB"))
    assert_that(captured_payload["asset"], equal_to("USD"))
    assert_that(captured_payload["quoteId"], none())
    assert_that(int(captured_payload["settlement"]["recipient"], 16), equal_to(int(BRIDGE_STARKNET_ADDRESS, 16)))


@pytest.mark.asyncio
async def test_withdraw_rejects_starknet_and_non_evm_wallets(aiohttp_server, create_trading_account):
    from x10.clients.rest import RestApiClient

    cctp_info = create_cctp_info()
    starknet_only_client = ClientModel(id=10, evm_wallet_address=None, starknet_wallet_address="0x1234")
    account_model = AccountModel(
        id=42,
        description="main",
        account_index=0,
        status="ACTIVE",
        l2_key="0x123",
        l2_vault=500001,
        bridge_starknet_address=BRIDGE_STARKNET_ADDRESS,
    )

    app = web.Application()
    app.router.add_get("/info/cctp", _serve_json(cctp_info))
    app.router.add_get("/user/client/info", _serve_json(starknet_only_client))
    app.router.add_get("/user/account/info", _serve_json(account_model))
    server = await aiohttp_server(app)

    url = f"http://{server.host}:{server.port}"
    config = dataclasses.replace(
        TESTNET_CONFIG, endpoints=dataclasses.replace(TESTNET_CONFIG.endpoints, api_base_url=url)
    )

    async with RestApiClient(config=config, stark_account=create_trading_account()) as rest_client:
        with pytest.raises(ValidationError):
            await rest_client.account.withdraw(amount=Decimal("10"), asset=get_asset_usd(), chain_id="STRK")

        with pytest.raises(ValidationError):
            await rest_client.account.withdraw(amount=Decimal("10"), asset=get_asset_usd(), chain_id="ARB")


@pytest.mark.asyncio
async def test_deposit_end_to_end_approve_and_burn(aiohttp_server, create_trading_account):
    from x10.clients.rest import RestApiClient

    eth_wallet = Account.create()
    sent_raw_txs: list[str] = []
    allowance_value = 0
    rpc_chain_id = 42161
    receipt_status = "0x1"

    client_model = ClientModel(id=10, evm_wallet_address=eth_wallet.address)
    account_model = AccountModel(
        id=42,
        description="main",
        account_index=0,
        status="ACTIVE",
        l2_key="0x123",
        l2_vault=500001,
        bridge_starknet_address=BRIDGE_STARKNET_ADDRESS,
    )

    async def handle_iris_quote(request: web.Request) -> web.StreamResponse:
        body = await request.json()
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "250000",
                "feeToken": body["feeToken"],
                "expiry": {"blockEstimatedAt": 2_000_000_000},
            }
        )

    async def handle_iris_messages(_request: web.Request) -> web.StreamResponse:
        return web.json_response({"messages": [{"status": "complete", "forwardState": "SUCCEEDED"}]})

    async def handle_iris_withdrawal_fee(_request: web.Request) -> web.StreamResponse:
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "100000000000000000",
                "feeToken": ZERO_ADDRESS,
            }
        )

    async def handle_rpc(request: web.Request) -> web.StreamResponse:
        req = await request.json()
        method = req["method"]
        if method == "eth_call":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(allowance_value)})
        if method == "eth_chainId":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(rpc_chain_id)})
        if method == "eth_getTransactionCount":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(len(sent_raw_txs))})
        if method == "eth_estimateGas":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(100_000)})
        if method == "eth_getBlockByNumber":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": {"baseFeePerGas": hex(1_000_000_000)}})
        if method == "eth_maxPriorityFeePerGas":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(100_000_000)})
        if method == "eth_sendRawTransaction":
            sent_raw_txs.append(req["params"][0])
            tx_hash = f"0x{len(sent_raw_txs):064x}"
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": tx_hash})
        if method == "eth_getTransactionReceipt":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": {"status": receipt_status}})
        raise AssertionError(f"Unexpected RPC method: {method}")

    cctp_info_holder: list[CctpInfoModel] = []

    async def handle_cctp_info(_request: web.Request) -> web.StreamResponse:
        return web.Response(text=_wrap_json(cctp_info_holder[0]))

    app = web.Application()
    app.router.add_get("/user/client/info", _serve_json(client_model))
    app.router.add_get("/user/account/info", _serve_json(account_model))
    app.router.add_post("/v2/quote/burn/usdc/3/26", handle_iris_quote)
    app.router.add_post("/v2/quote/burn/usdc/26/3", handle_iris_withdrawal_fee)
    app.router.add_get("/v2/messages/3", handle_iris_messages)
    app.router.add_post("/rpc", handle_rpc)
    app.router.add_get("/info/cctp", handle_cctp_info)

    server = await aiohttp_server(app)
    base_url = f"http://{server.host}:{server.port}"
    cctp_info_holder.append(create_cctp_info(iris_base_url=base_url))

    config = dataclasses.replace(
        TESTNET_CONFIG, endpoints=dataclasses.replace(TESTNET_CONFIG.endpoints, api_base_url=base_url)
    )

    async with RestApiClient(config=config, stark_account=create_trading_account()) as rest_client:
        prepared = await rest_client.account.prepare_deposit(
            amount=Decimal("10"),
            chain_id="ARB",
            asset_symbol="USD",
            transfer_speed=CctpTransferSpeed.FAST,
        )
        assert_that(bytes.fromhex(prepared.approve_tx.data[2:])[:4], equal_to(ERC20_APPROVE_SELECTOR))
        assert_that(prepared.quote.burn_amount_units, equal_to(9_750_000))

        result = await rest_client.account.deposit(
            amount=Decimal("10"),
            chain_id="ARB",
            asset_symbol="USD",
            rpc_url=f"{base_url}/rpc",
            sign_transaction=lambda tx: bytes(eth_wallet.sign_transaction(tx).raw_transaction),
            poll_interval_seconds=0.01,
        )

        assert_that(result.approval_tx_hash, equal_to(f"0x{1:064x}"))
        assert_that(result.tx_hash, equal_to(f"0x{2:064x}"))
        assert_that(result.source_domain, equal_to(3))
        assert_that(len(sent_raw_txs), equal_to(2))

        allowance_value = 100_000_000
        result_no_approve = await rest_client.account.deposit(
            amount=Decimal("10"),
            chain_id="ARB",
            asset_symbol="USD",
            rpc_url=f"{base_url}/rpc",
            sign_transaction=lambda tx: bytes(eth_wallet.sign_transaction(tx).raw_transaction),
            poll_interval_seconds=0.01,
        )
        assert_that(result_no_approve.approval_tx_hash, none())
        assert_that(result_no_approve.tx_hash, equal_to(f"0x{3:064x}"))

        status = await rest_client.account.get_deposit_status(
            source_domain=result.source_domain,
            tx_hash=result.tx_hash,
        )
        assert_that(status.state, equal_to(IrisMessageState.COMPLETE))

        fee = await rest_client.account.get_withdrawal_fee(chain_id="ARB", asset_symbol="USD")
        assert_that(fee.fee_usd, equal_to(Decimal("0.1")))

        rpc_chain_id = 1
        with pytest.raises(ValidationError):
            await rest_client.account.deposit(
                amount=Decimal("10"),
                chain_id="ARB",
                asset_symbol="USD",
                rpc_url=f"{base_url}/rpc",
                sign_transaction=lambda tx: bytes(eth_wallet.sign_transaction(tx).raw_transaction),
                poll_interval_seconds=0.01,
            )

        rpc_chain_id = 42161
        receipt_status = "0x0"
        with pytest.raises(SdkError):
            await rest_client.account.deposit(
                amount=Decimal("10"),
                chain_id="ARB",
                asset_symbol="USD",
                rpc_url=f"{base_url}/rpc",
                sign_transaction=lambda tx: bytes(eth_wallet.sign_transaction(tx).raw_transaction),
                poll_interval_seconds=0.01,
            )


@pytest.mark.asyncio
async def test_deposit_refreshes_expired_quote_without_approval(aiohttp_server, create_trading_account):
    from x10.clients.rest import RestApiClient

    eth_wallet = Account.create()
    quote_calls = 0
    sent_raw_txs: list[str] = []

    client_model = ClientModel(id=10, evm_wallet_address=eth_wallet.address)
    account_model = AccountModel(
        id=42,
        description="main",
        account_index=0,
        status="ACTIVE",
        l2_key="0x123",
        l2_vault=500001,
        bridge_starknet_address=BRIDGE_STARKNET_ADDRESS,
    )

    async def handle_iris_quote(request: web.Request) -> web.StreamResponse:
        nonlocal quote_calls
        quote_calls += 1
        body = await request.json()
        is_first_quote = quote_calls <= 2
        return web.json_response(
            {
                "signedQuote": "0xdeadbeef" if is_first_quote else "0xcafebabe",
                "feeTotalAmount": "250000",
                "feeToken": body["feeToken"],
                "expiry": {"blockEstimatedAt": 1 if is_first_quote else 2_000_000_000},
            }
        )

    async def handle_rpc(request: web.Request) -> web.StreamResponse:
        req = await request.json()
        method = req["method"]
        if method == "eth_call":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(100_000_000)})
        if method == "eth_chainId":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(42161)})
        if method == "eth_getTransactionCount":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(len(sent_raw_txs))})
        if method == "eth_estimateGas":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(100_000)})
        if method == "eth_getBlockByNumber":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": {"baseFeePerGas": hex(1_000_000_000)}})
        if method == "eth_maxPriorityFeePerGas":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": hex(100_000_000)})
        if method == "eth_sendRawTransaction":
            sent_raw_txs.append(req["params"][0])
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": f"0x{len(sent_raw_txs):064x}"})
        if method == "eth_getTransactionReceipt":
            return web.json_response({"jsonrpc": "2.0", "id": 1, "result": {"status": "0x1"}})
        raise AssertionError(f"Unexpected RPC method: {method}")

    cctp_info_holder: list[CctpInfoModel] = []

    async def handle_cctp_info(_request: web.Request) -> web.StreamResponse:
        return web.Response(text=_wrap_json(cctp_info_holder[0]))

    app = web.Application()
    app.router.add_get("/user/client/info", _serve_json(client_model))
    app.router.add_get("/user/account/info", _serve_json(account_model))
    app.router.add_post("/v2/quote/burn/usdc/3/26", handle_iris_quote)
    app.router.add_post("/rpc", handle_rpc)
    app.router.add_get("/info/cctp", handle_cctp_info)

    server = await aiohttp_server(app)
    base_url = f"http://{server.host}:{server.port}"
    cctp_info_holder.append(create_cctp_info(iris_base_url=base_url))

    config = dataclasses.replace(
        TESTNET_CONFIG, endpoints=dataclasses.replace(TESTNET_CONFIG.endpoints, api_base_url=base_url)
    )

    async with RestApiClient(config=config, stark_account=create_trading_account()) as rest_client:
        result = await rest_client.account.deposit(
            amount=Decimal("10"),
            chain_id="ARB",
            asset_symbol="USD",
            rpc_url=f"{base_url}/rpc",
            sign_transaction=lambda tx: bytes(eth_wallet.sign_transaction(tx).raw_transaction),
            poll_interval_seconds=0.01,
        )

    assert_that(result.approval_tx_hash, none())
    assert_that(len(sent_raw_txs), equal_to(1))
    assert_that(quote_calls, equal_to(4))
    assert_that(result.quote.signed_quote, equal_to("0xcafebabe"))
