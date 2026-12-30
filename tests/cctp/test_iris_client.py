from decimal import Decimal

import aiohttp
import pytest
from aiohttp import web
from hamcrest import assert_that, equal_to

from tests.fixtures.cctp import create_cctp_info
from x10.cctp.hook_data import encode_cctp_deposit_hook_data
from x10.cctp.iris_client import (
    ZERO_ADDRESS,
    fetch_cctp_deposit_quote,
    fetch_cctp_withdrawal_fee,
    fetch_iris_message_status,
    find_deposit_route,
    find_withdrawal_route,
    to_token_units,
)
from x10.errors import ValidationError
from x10.models.cctp import CctpProtocol, CctpTransferSpeed, IrisMessageState

DEPOSITOR = "0x1234567890abcdef1234567890abcdef12345678"
MOCK_SIGNED_QUOTE = "0xdeadbeef"
HOOK_DATA = encode_cctp_deposit_hook_data(7, DEPOSITOR)


@pytest.mark.asyncio
async def test_fetch_cctp_v2_usdc_two_pass_quote(aiohttp_server):
    seen_amounts: list[str] = []
    seen_request_types: list[list[str]] = []

    async def handle_quote(request: web.Request):
        body = await request.json()
        seen_amounts.append(body["amount"])
        seen_request_types.append([item["type"] for item in body["requests"]])
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "250000",
                "feeToken": body["feeToken"],
                "expiry": {"blockEstimatedAt": 1_800_000_000},
                "metadata": {"exchangeRates": {"feeTokenUsd": "1.0"}},
            }
        )

    app = web.Application()
    app.router.add_post("/v2/quote/burn/usdc/3/26", handle_quote)
    server = await aiohttp_server(app)

    info = create_cctp_info(iris_base_url=f"http://{server.host}:{server.port}")
    asset, route = find_deposit_route(info, chain="ARB", asset_symbol="USD")

    async with aiohttp.ClientSession() as session:
        quote = await fetch_cctp_deposit_quote(
            session,
            cctp_info=info,
            asset=asset,
            route=route,
            amount=Decimal("10"),
            hook_data=HOOK_DATA,
        )

    assert_that(seen_amounts, equal_to(["10000000", "9750000"]))
    assert_that(seen_request_types, equal_to([["FORWARD", "PRE_FINALITY"], ["FORWARD", "PRE_FINALITY"]]))
    assert_that(quote.protocol, equal_to(CctpProtocol.CCTP_V2))
    assert_that(quote.burn_amount_units, equal_to(9_750_000))
    assert_that(quote.receive_amount_units, equal_to(9_750_000))
    assert_that(quote.fee_total_units, equal_to(250_000))
    assert_that(quote.approval_required_units, equal_to(10_000_000))
    assert_that(quote.native_fee_value, equal_to(0))
    assert_that(quote.pre_finality, equal_to(True))
    assert_that(quote.expires_at_ms, equal_to(1_800_000_000_000))


@pytest.mark.asyncio
async def test_fetch_cctp_v2_usdc_standard_and_fallback(aiohttp_server):
    calls: list[list[str]] = []

    async def handle_quote(request: web.Request):
        body = await request.json()
        req_types = [item["type"] for item in body["requests"]]
        calls.append(req_types)
        if "PRE_FINALITY" in req_types:
            return web.json_response(
                {"errorCode": "PRE_FINALITY_UNAVAILABLE", "message": "Fast transfer unavailable"},
                status=400,
            )
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "20000",
                "feeToken": body["feeToken"],
                "expiry": {"timestamp": 1_800_000_100},
            }
        )

    app = web.Application()
    app.router.add_post("/v2/quote/burn/usdc/0/26", handle_quote)
    server = await aiohttp_server(app)

    info = create_cctp_info(iris_base_url=f"http://{server.host}:{server.port}")
    asset, route = find_deposit_route(info, chain="ETH", asset_symbol="USD")

    async with aiohttp.ClientSession() as session:
        quote = await fetch_cctp_deposit_quote(
            session,
            cctp_info=info,
            asset=asset,
            route=route,
            amount=Decimal("100"),
            hook_data=HOOK_DATA,
            transfer_speed=CctpTransferSpeed.FAST,
        )

    assert_that(calls, equal_to([["FORWARD", "PRE_FINALITY"], ["FORWARD"], ["FORWARD"]]))
    assert_that(quote.pre_finality, equal_to(False))
    assert_that(quote.burn_amount_units, equal_to(99_980_000))


@pytest.mark.asyncio
async def test_fetch_cctp_v2_usdc_rejects_amount_below_fee(aiohttp_server):
    async def handle_quote(request: web.Request):
        body = await request.json()
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "500000",
                "feeToken": body["feeToken"],
            }
        )

    app = web.Application()
    app.router.add_post("/v2/quote/burn/usdc/3/26", handle_quote)
    server = await aiohttp_server(app)

    info = create_cctp_info(iris_base_url=f"http://{server.host}:{server.port}")
    asset, route = find_deposit_route(info, chain="ARB", asset_symbol="USD")

    async with aiohttp.ClientSession() as session:
        with pytest.raises(ValidationError):
            await fetch_cctp_deposit_quote(
                session,
                cctp_info=info,
                asset=asset,
                route=route,
                amount=Decimal("0.5"),
                hook_data=HOOK_DATA,
            )


@pytest.mark.asyncio
async def test_fetch_cctpx_quote_with_fx_fallback(aiohttp_server):
    calls: list[list[str]] = []
    info_template = create_cctp_info()
    xten_token_id = info_template.assets[2].token_id

    async def handle_quote(request: web.Request):
        body = await request.json()
        req_types = [item["type"] for item in body["requests"]]
        calls.append(req_types)
        assert_that(body["feeToken"], equal_to(ZERO_ADDRESS))
        if "PRE_FINALITY" in req_types:
            return web.json_response(
                {"errorCode": "FX_SYMBOL_NOT_CONFIGURED", "message": "FX symbol missing"},
                status=400,
            )
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "500000000000000",
                "feeToken": ZERO_ADDRESS,
                "expiry": {"blockEstimatedAt": 1_800_000_200},
            }
        )

    app = web.Application()
    app.router.add_post(f"/v2/quote/cctpx/{xten_token_id}/0/26", handle_quote)
    server = await aiohttp_server(app)

    info = create_cctp_info(iris_base_url=f"http://{server.host}:{server.port}")
    asset, route = find_deposit_route(info, chain="ETH", asset_symbol="XTENSPOT")

    async with aiohttp.ClientSession() as session:
        quote = await fetch_cctp_deposit_quote(
            session,
            cctp_info=info,
            asset=asset,
            route=route,
            amount=Decimal("25"),
            hook_data=HOOK_DATA,
            transfer_speed=CctpTransferSpeed.FAST,
        )

    assert_that(calls, equal_to([["PRE_FINALITY", "FORWARD"], ["FORWARD"]]))
    assert_that(quote.protocol, equal_to(CctpProtocol.CCTPX))
    assert_that(quote.burn_amount_units, equal_to(25_000_000))
    assert_that(quote.approval_required_units, equal_to(25_000_000))
    assert_that(quote.native_fee_value, equal_to(500_000_000_000_000))
    assert_that(quote.pre_finality, equal_to(False))


@pytest.mark.asyncio
async def test_fetch_cctp_withdrawal_fees(aiohttp_server):
    info_template = create_cctp_info()
    eth_token_id = info_template.assets[1].token_id

    async def handle_usdc_fee(request: web.Request):
        body = await request.json()
        assert_that(body, equal_to({"amount": "1", "requests": [{"type": "FORWARD"}]}))
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "250000000000000000",
                "feeToken": ZERO_ADDRESS,
            }
        )

    async def handle_eth_fee(request: web.Request):
        body = await request.json()
        assert_that(body["requests"][0]["params"]["destinationAddress"], equal_to(DEPOSITOR))
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": "1500000000000000000",
                "feeToken": ZERO_ADDRESS,
            }
        )

    app = web.Application()
    app.router.add_post("/v2/quote/burn/usdc/26/3", handle_usdc_fee)
    app.router.add_post(f"/v2/quote/cctpx/{eth_token_id}/26/0", handle_eth_fee)
    server = await aiohttp_server(app)

    info = create_cctp_info(iris_base_url=f"http://{server.host}:{server.port}")

    async with aiohttp.ClientSession() as session:
        arb_usd_fee = await fetch_cctp_withdrawal_fee(session, cctp_info=info, chain="ARB", asset_symbol="USD")
        eth_fee = await fetch_cctp_withdrawal_fee(
            session, cctp_info=info, chain="ETH", asset_symbol="ETHSPOT", recipient=DEPOSITOR
        )
        arc_fee = await fetch_cctp_withdrawal_fee(session, cctp_info=info, chain="ARC", asset_symbol="USD")
        xten_fee = await fetch_cctp_withdrawal_fee(session, cctp_info=info, chain="ETH", asset_symbol="XTENSPOT")

    assert_that(arb_usd_fee.fee_usd, equal_to(Decimal("0.25")))
    assert_that(eth_fee.fee_usd, equal_to(Decimal("1.5")))
    assert_that(arc_fee.fee_usd, equal_to(Decimal("0")))
    assert_that(xten_fee.fee_usd, equal_to(Decimal("0")))


@pytest.mark.asyncio
async def test_fetch_iris_message_status(aiohttp_server):
    async def handle_messages(request: web.Request):
        tx_hash = request.query.get("transactionHash")
        if tx_hash == "0x404":
            return web.Response(status=404)
        if tx_hash == "0xcomplete":
            return web.json_response({"messages": [{"status": "complete", "forwardState": "SUCCEEDED"}]})
        if tx_hash == "0xattested_pending_forward":
            return web.json_response({"messages": [{"status": "complete", "forwardState": "PENDING"}]})
        if tx_hash == "0xattested_no_forward":
            return web.json_response({"messages": [{"status": "complete"}]})
        if tx_hash == "0xfailed":
            return web.json_response({"messages": [{"status": "complete", "forwardState": "PERMANENTLY_FAILED"}]})
        return web.json_response({"messages": [{"status": "pending_confirmations", "forwardState": "PENDING"}]})

    app = web.Application()
    app.router.add_get("/v2/messages/3", handle_messages)
    server = await aiohttp_server(app)
    base_url = f"http://{server.host}:{server.port}"

    async with aiohttp.ClientSession() as session:
        s404 = await fetch_iris_message_status(session, iris_base_url=base_url, source_domain=3, tx_hash="0x404")
        s_ok = await fetch_iris_message_status(session, iris_base_url=base_url, source_domain=3, tx_hash="0xcomplete")
        s_att_pend = await fetch_iris_message_status(
            session, iris_base_url=base_url, source_domain=3, tx_hash="0xattested_pending_forward"
        )
        s_att_none = await fetch_iris_message_status(
            session, iris_base_url=base_url, source_domain=3, tx_hash="0xattested_no_forward"
        )
        s_fail = await fetch_iris_message_status(session, iris_base_url=base_url, source_domain=3, tx_hash="0xfailed")
        s_wait = await fetch_iris_message_status(session, iris_base_url=base_url, source_domain=3, tx_hash="0xwait")

    assert_that(s404.state, equal_to(IrisMessageState.PENDING))
    assert_that(s_ok.state, equal_to(IrisMessageState.COMPLETE))
    assert_that(s_ok.forward_state, equal_to("SUCCEEDED"))
    assert_that(s_att_pend.state, equal_to(IrisMessageState.PENDING))
    assert_that(s_att_pend.forward_state, equal_to("PENDING"))
    assert_that(s_att_none.state, equal_to(IrisMessageState.PENDING))
    assert_that(s_fail.state, equal_to(IrisMessageState.FAILED))
    assert_that(s_fail.forward_state, equal_to("PERMANENTLY_FAILED"))
    assert_that(s_wait.state, equal_to(IrisMessageState.PENDING))


@pytest.mark.asyncio
async def test_fetch_cctp_v2_usdc_requotes_when_second_fee_increases(aiohttp_server):
    fees = iter(["250000", "300000", "300000"])
    seen_amounts: list[str] = []

    async def handle_quote(request: web.Request):
        body = await request.json()
        seen_amounts.append(body["amount"])
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": next(fees),
                "feeToken": body["feeToken"],
                "expiry": {"blockEstimatedAt": 1_800_000_000},
            }
        )

    app = web.Application()
    app.router.add_post("/v2/quote/burn/usdc/3/26", handle_quote)
    server = await aiohttp_server(app)

    info = create_cctp_info(iris_base_url=f"http://{server.host}:{server.port}")
    asset, route = find_deposit_route(info, chain="ARB", asset_symbol="USD")

    async with aiohttp.ClientSession() as session:
        quote = await fetch_cctp_deposit_quote(
            session,
            cctp_info=info,
            asset=asset,
            route=route,
            amount=Decimal("10"),
            hook_data=HOOK_DATA,
        )

    assert_that(seen_amounts, equal_to(["10000000", "9750000", "9700000"]))
    assert_that(quote.burn_amount_units, equal_to(9_700_000))
    assert_that(quote.fee_total_units, equal_to(300_000))
    assert_that(quote.approval_required_units, equal_to(10_000_000))


@pytest.mark.asyncio
async def test_fetch_cctp_v2_usdc_rejects_when_requote_still_exceeds_deposit(aiohttp_server):
    fees = iter(["250000", "300000", "350000"])

    async def handle_quote(request: web.Request):
        body = await request.json()
        return web.json_response(
            {
                "signedQuote": MOCK_SIGNED_QUOTE,
                "feeTotalAmount": next(fees),
                "feeToken": body["feeToken"],
            }
        )

    app = web.Application()
    app.router.add_post("/v2/quote/burn/usdc/3/26", handle_quote)
    server = await aiohttp_server(app)

    info = create_cctp_info(iris_base_url=f"http://{server.host}:{server.port}")
    asset, route = find_deposit_route(info, chain="ARB", asset_symbol="USD")

    async with aiohttp.ClientSession() as session:
        with pytest.raises(ValidationError):
            await fetch_cctp_deposit_quote(
                session,
                cctp_info=info,
                asset=asset,
                route=route,
                amount=Decimal("10"),
                hook_data=HOOK_DATA,
            )


def test_to_token_units_rejects_fractional_and_non_finite_amounts():
    assert_that(to_token_units(Decimal("1.000000"), 6), equal_to(1_000_000))
    assert_that(to_token_units(Decimal("1.234567"), 6), equal_to(1_234_567))

    for bad_amount in [
        Decimal("1.0000006"),
        Decimal("0.0000001"),
        Decimal("0"),
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ]:
        with pytest.raises(ValidationError):
            to_token_units(bad_amount, 6)


def test_route_validation_rejects_starknet_and_unsupported():
    info = create_cctp_info()

    with pytest.raises(ValidationError):
        find_deposit_route(info, chain="STRK", asset_symbol="USD")

    with pytest.raises(ValidationError):
        find_withdrawal_route(info, chain="STRK", asset_symbol="USD")

    with pytest.raises(ValidationError):
        find_withdrawal_route(info, chain="ARB", asset_symbol="ETHSPOT")

    disabled_info = create_cctp_info(deposit_receiver="")
    with pytest.raises(ValidationError):
        find_deposit_route(disabled_info, chain="ARB", asset_symbol="USD")
