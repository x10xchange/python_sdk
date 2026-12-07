import pytest
from eth_abi import decode as abi_decode
from hamcrest import assert_that, equal_to

from tests.fixtures.cctp import create_cctp_info
from x10.cctp.calldata import (
    CCTPX_FAST_FINALITY,
    CCTPX_STANDARD_FINALITY,
    CROSS_CHAIN_TRANSFER_SELECTOR,
    DEPOSIT_FOR_BURN_WITH_HOOK_AND_FEES_SELECTOR,
    ERC20_ALLOWANCE_SELECTOR,
    ERC20_APPROVE_SELECTOR,
    build_cctp_deposit_transactions,
    encode_erc20_allowance,
    encode_erc20_approve,
)
from x10.cctp.hook_data import address_to_bytes32, encode_cctp_deposit_hook_data
from x10.errors import ValidationError
from x10.models.cctp import CctpDepositQuoteModel, CctpProtocol, CctpTransferSpeed

DEPOSITOR = "0x1234567890abcdef1234567890abcdef12345678"
MOCK_SIGNED_QUOTE = "0xdeadbeef"


def test_known_erc20_and_cctpx_selectors():
    assert_that(ERC20_APPROVE_SELECTOR.hex(), equal_to("095ea7b3"))
    assert_that(ERC20_ALLOWANCE_SELECTOR.hex(), equal_to("dd62ed3e"))
    assert_that(CROSS_CHAIN_TRANSFER_SELECTOR.hex(), equal_to("780c5acf"))


def test_encode_erc20_approve_and_allowance():
    spender = "0x71f54F818671cD0D7ea140Da213e5C8b5C92a408"
    approve_data = encode_erc20_approve(spender, 10_000_000)
    raw = bytes.fromhex(approve_data[2:])
    assert_that(raw[:4], equal_to(ERC20_APPROVE_SELECTOR))
    decoded_spender, decoded_amount = abi_decode(["address", "uint256"], raw[4:])
    assert_that(decoded_spender.lower(), equal_to(spender.lower()))
    assert_that(decoded_amount, equal_to(10_000_000))

    allowance_data = encode_erc20_allowance(DEPOSITOR, spender)
    raw_allowance = bytes.fromhex(allowance_data[2:])
    assert_that(raw_allowance[:4], equal_to(ERC20_ALLOWANCE_SELECTOR))
    decoded_owner, decoded_allowance_spender = abi_decode(["address", "address"], raw_allowance[4:])
    assert_that(decoded_owner.lower(), equal_to(DEPOSITOR.lower()))
    assert_that(decoded_allowance_spender.lower(), equal_to(spender.lower()))


def test_build_cctp_v2_deposit_transactions():
    info = create_cctp_info()
    usd_asset = info.assets[0]
    arb_route = usd_asset.deposit_routes[2]
    hook_data = encode_cctp_deposit_hook_data(7, DEPOSITOR)

    quote = CctpDepositQuoteModel(
        protocol=CctpProtocol.CCTP_V2,
        chain=arb_route.chain,
        evm_chain_id=arb_route.evm_chain_id,
        source_domain=arb_route.domain_id,
        destination_domain=info.arc_domain,
        token_address=arb_route.token_address,
        spender_address=arb_route.spender_address,
        signed_quote=MOCK_SIGNED_QUOTE,
        fee_total_units=250_000,
        fee_token=arb_route.token_address,
        burn_amount_units=9_750_000,
        receive_amount_units=9_750_000,
        approval_required_units=10_000_000,
        native_fee_value=0,
        transfer_speed=CctpTransferSpeed.FAST,
        pre_finality=True,
        expires_at_ms=9_999_999_999_000,
        hook_data=hook_data,
    )

    txs = build_cctp_deposit_transactions(
        cctp_info=info,
        asset=usd_asset,
        route=arb_route,
        quote=quote,
        refund_address=DEPOSITOR,
    )

    assert_that(txs.approve_tx.chain_id, equal_to(42161))
    assert_that(txs.approve_tx.to.lower(), equal_to(arb_route.token_address.lower()))
    assert_that(txs.approve_tx.value, equal_to(0))

    assert_that(txs.deposit_tx.chain_id, equal_to(42161))
    assert_that(txs.deposit_tx.to.lower(), equal_to(info.token_messenger_with_fees.lower()))
    assert_that(txs.deposit_tx.value, equal_to(0))

    raw = bytes.fromhex(txs.deposit_tx.data[2:])
    assert_that(raw[:4], equal_to(DEPOSIT_FOR_BURN_WITH_HOOK_AND_FEES_SELECTOR))
    (
        amount,
        destination_domain,
        mint_recipient,
        burn_token,
        destination_caller,
        decoded_hook,
        claim,
    ) = abi_decode(["uint256", "uint32", "bytes32", "address", "bytes32", "bytes", "(bytes,address)"], raw[4:])
    assert_that(amount, equal_to(9_750_000))
    assert_that(destination_domain, equal_to(26))
    assert_that(mint_recipient, equal_to(address_to_bytes32(info.deposit_receiver or "")))
    assert_that(burn_token.lower(), equal_to(arb_route.token_address.lower()))
    assert_that(destination_caller, equal_to(b"\x00" * 32))
    assert_that("0x" + decoded_hook.hex(), equal_to(hook_data))
    assert_that("0x" + claim[0].hex(), equal_to(MOCK_SIGNED_QUOTE))
    assert_that(claim[1].lower(), equal_to(DEPOSITOR.lower()))


@pytest.mark.parametrize(
    "pre_finality,expected_threshold",
    [(True, CCTPX_FAST_FINALITY), (False, CCTPX_STANDARD_FINALITY)],
)
def test_build_cctpx_deposit_transactions(pre_finality: bool, expected_threshold: int):
    info = create_cctp_info()
    eth_asset = info.assets[1]
    eth_route = eth_asset.deposit_routes[0]
    hook_data = encode_cctp_deposit_hook_data(99, DEPOSITOR)

    quote = CctpDepositQuoteModel(
        protocol=CctpProtocol.CCTPX,
        chain=eth_route.chain,
        evm_chain_id=eth_route.evm_chain_id,
        source_domain=eth_route.domain_id,
        destination_domain=info.arc_domain,
        token_address=eth_route.token_address,
        spender_address=eth_route.spender_address,
        signed_quote=MOCK_SIGNED_QUOTE,
        fee_total_units=123_456_789,
        fee_token="0x0000000000000000000000000000000000000000",
        burn_amount_units=10**18,
        receive_amount_units=10**18,
        approval_required_units=10**18,
        native_fee_value=123_456_789,
        transfer_speed=CctpTransferSpeed.FAST if pre_finality else CctpTransferSpeed.STANDARD,
        pre_finality=pre_finality,
        expires_at_ms=9_999_999_999_000,
        hook_data=hook_data,
    )

    txs = build_cctp_deposit_transactions(
        cctp_info=info,
        asset=eth_asset,
        route=eth_route,
        quote=quote,
        refund_address=DEPOSITOR,
    )

    assert_that(txs.deposit_tx.to.lower(), equal_to(info.cross_chain_token_service.lower()))
    assert_that(txs.deposit_tx.value, equal_to(123_456_789))

    raw = bytes.fromhex(txs.deposit_tx.data[2:])
    assert_that(raw[:4], equal_to(CROSS_CHAIN_TRANSFER_SELECTOR))
    (
        token_id,
        amount,
        destination_domain,
        destination_address,
        destination_caller,
        min_finality_threshold,
        claim,
        auto_execute_hook_data,
        decoded_hook,
    ) = abi_decode(
        ["bytes32", "uint256", "uint32", "bytes", "bytes32", "uint32", "(bytes,address)", "bool", "bytes"],
        raw[4:],
    )
    assert_that("0x" + token_id.hex(), equal_to(eth_asset.token_id))
    assert_that(amount, equal_to(10**18))
    assert_that(destination_domain, equal_to(26))
    assert_that(len(destination_address), equal_to(20))
    assert_that("0x" + destination_address.hex(), equal_to((info.deposit_receiver or "").lower()))
    assert_that(destination_caller, equal_to(b"\x00" * 32))
    assert_that(min_finality_threshold, equal_to(expected_threshold))
    assert_that("0x" + claim[0].hex(), equal_to(MOCK_SIGNED_QUOTE))
    assert_that(claim[1].lower(), equal_to(DEPOSITOR.lower()))
    assert_that(auto_execute_hook_data, equal_to(False))
    assert_that("0x" + decoded_hook.hex(), equal_to(hook_data))


def test_build_cctp_deposit_transactions_rejects_insufficient_approval():
    info = create_cctp_info()
    usd_asset = info.assets[0]
    arb_route = usd_asset.deposit_routes[2]
    quote = CctpDepositQuoteModel(
        protocol=CctpProtocol.CCTP_V2,
        chain=arb_route.chain,
        evm_chain_id=arb_route.evm_chain_id,
        source_domain=arb_route.domain_id,
        destination_domain=info.arc_domain,
        token_address=arb_route.token_address,
        spender_address=arb_route.spender_address,
        signed_quote=MOCK_SIGNED_QUOTE,
        fee_total_units=250_000,
        fee_token=arb_route.token_address,
        burn_amount_units=9_750_000,
        receive_amount_units=9_750_000,
        approval_required_units=10_000_000,
        native_fee_value=0,
        transfer_speed=CctpTransferSpeed.FAST,
        pre_finality=True,
        expires_at_ms=9_999_999_999_000,
        hook_data=encode_cctp_deposit_hook_data(7, DEPOSITOR),
    )

    with pytest.raises(ValidationError):
        build_cctp_deposit_transactions(
            cctp_info=info,
            asset=usd_asset,
            route=arb_route,
            quote=quote,
            refund_address=DEPOSITOR,
            approval_amount_units=9_999_999,
        )
