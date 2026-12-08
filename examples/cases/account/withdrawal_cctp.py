import logging
from asyncio import run
from decimal import Decimal

from examples.utils import create_rest_client
from x10.config import MAINNET_CONFIG
from x10.errors import ValidationError

LOGGER = logging.getLogger()
FEE_THRESHOLD_USD = Decimal("2")


async def run_example():
    async with create_rest_client() as rest_client:
        if rest_client.config != MAINNET_CONFIG:
            raise ValidationError("Example works on MAINNET only with EVM wallets")

        amount_usdc = Decimal("5")
        chain_id = "ARB"
        asset_symbol = "USD"

        assets = (await rest_client.info.get_assets()).data or []
        asset = next((item for item in assets if item.symbol == asset_symbol), None)
        if asset is None:
            LOGGER.error("%s asset not found", asset_symbol)
            return

        fee = await rest_client.account.get_withdrawal_fee(
            chain_id=chain_id,
            asset_symbol=asset_symbol,
        )
        LOGGER.info("Estimated CCTP withdrawal fee: %s USD", fee.fee_usd)

        if fee.fee_usd > FEE_THRESHOLD_USD:
            LOGGER.warning("Fee is too high: %s USD", fee.fee_usd)
            return

        LOGGER.info("Creating CCTP withdrawal of %s %s to %s...", amount_usdc, asset_symbol, chain_id)

        withdrawal_id = (
            await rest_client.account.withdraw(
                amount=amount_usdc,
                asset=asset,
                chain_id=chain_id,
            )
        ).data

        LOGGER.info("Withdrawal created: %s", withdrawal_id)


if __name__ == "__main__":
    run(main=run_example())
