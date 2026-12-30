import logging
from asyncio import run
from decimal import Decimal

from eth_account import Account
from eth_account.signers.local import LocalAccount

from examples.utils import create_rest_client
from x10.config import MAINNET_CONFIG
from x10.errors import ValidationError
from x10.models.cctp import CctpTransferSpeed
from x10.utils.string import is_hex_string

LOGGER = logging.getLogger()


async def run_example():
    async with create_rest_client() as rest_client:
        if rest_client.config != MAINNET_CONFIG:
            raise ValidationError("Example works on MAINNET only with EVM wallets")

        eth_private_key = "<PRIVATE_KEY>"
        rpc_url = "<ARBITRUM_RPC_URL>"
        amount_usdc = Decimal("10")
        chain_id = "ARB"
        asset_symbol = "USD"

        assert is_hex_string(eth_private_key), "`eth_private_key` must be a hex string"

        eth_local_account: LocalAccount = Account.from_key(eth_private_key)

        quote = await rest_client.account.get_deposit_quote(
            amount=amount_usdc,
            chain_id=chain_id,
            asset_symbol=asset_symbol,
            transfer_speed=CctpTransferSpeed.FAST,
        )
        LOGGER.info(
            "CCTP deposit quote: fee=%s units, receive=%s units, pre_finality=%s",
            quote.fee_total_units,
            quote.receive_amount_units,
            quote.pre_finality,
        )

        result = await rest_client.account.deposit(
            amount=amount_usdc,
            chain_id=chain_id,
            asset_symbol=asset_symbol,
            rpc_url=rpc_url,
            sign_transaction=lambda tx: bytes(eth_local_account.sign_transaction(tx).raw_transaction),
            transfer_speed=CctpTransferSpeed.FAST,
        )
        LOGGER.info(
            "Deposit submitted: tx_hash=%s approval_tx_hash=%s source_domain=%s",
            result.tx_hash,
            result.approval_tx_hash,
            result.source_domain,
        )

        status = await rest_client.account.get_deposit_status(
            source_domain=result.source_domain,
            tx_hash=result.tx_hash,
        )
        LOGGER.info("Circle Iris forwarding status: %s (%s)", status.state, status.forward_state)


if __name__ == "__main__":
    run(main=run_example())
