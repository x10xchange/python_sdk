from decimal import Decimal

import freezegun
from hamcrest import assert_that, equal_to, none

from tests.fixtures.asset import get_asset_usd
from x10.config import TESTNET_CONFIG
from x10.models.asset import AssetModel, AssetType
from x10.signing.withdrawal_object import create_withdrawal_object


@freezegun.freeze_time("2025-01-01 00:00:00")
def test_create_withdrawal_object_uses_asset_symbol_and_no_quote(create_trading_account):
    account = create_trading_account()
    eth_spot = AssetModel(
        id=134,
        name="ETHSPOT",
        symbol="ETHSPOT",
        precision=6,
        is_active=True,
        is_collateral=False,
        starkex_id=0x2,
        starkex_resolution=1_000_000,
        l1_id="0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
        l1_resolution=10**18,
        version=1,
        type=AssetType.SPOT,
        can_be_used_as_collateral=True,
        arc_address="0x128cC466B61f542da60c70e3aA11c10e19B84EDB",
    )

    withdrawal = create_withdrawal_object(
        amount=Decimal("1.5"),
        asset=eth_spot,
        recipient_stark_address="0x1234",
        stark_account=account,
        config=TESTNET_CONFIG,
        account_id=42,
        chain_id="ETH",
        nonce=999,
    )

    assert_that(withdrawal.asset, equal_to("ETHSPOT"))
    assert_that(withdrawal.chain_id, equal_to("ETH"))
    assert_that(withdrawal.quote_id, none())
    assert_that(withdrawal.settlement.amount, equal_to(1_500_000))
    assert_that(withdrawal.settlement.collateral_id, equal_to(0x2))
    assert_that(withdrawal.settlement.recipient, equal_to(0x1234))


@freezegun.freeze_time("2025-01-01 00:00:00")
def test_create_withdrawal_object_accepts_settlement_asset(create_trading_account):
    account = create_trading_account()
    usd = get_asset_usd().to_settlement_asset()

    withdrawal = create_withdrawal_object(
        amount=Decimal("10"),
        asset=usd,
        recipient_stark_address="0xabcd",
        stark_account=account,
        config=TESTNET_CONFIG,
        account_id=7,
        chain_id="ARB",
        nonce=123,
    )

    assert_that(withdrawal.asset, equal_to("USD"))
    assert_that(withdrawal.chain_id, equal_to("ARB"))
    assert_that(withdrawal.settlement.amount, equal_to(10_000_000))
