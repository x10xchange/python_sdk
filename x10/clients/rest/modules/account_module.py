import time
from decimal import Decimal
from typing import List, Optional

from x10.cctp.calldata import build_cctp_deposit_transactions
from x10.cctp.evm_rpc import (
    SignTransactionCallback,
    get_erc20_allowance,
    send_evm_transaction,
)
from x10.cctp.hook_data import encode_cctp_deposit_hook_data
from x10.cctp.iris_client import (
    STARKNET_CHAIN_CODE,
    fetch_cctp_deposit_quote,
    fetch_cctp_withdrawal_fee,
    fetch_iris_message_status,
    find_deposit_route,
    find_withdrawal_route,
)
from x10.clients.rest.modules.base_module import BaseModule
from x10.clients.rest.modules.info_module import InfoModule
from x10.core.amount import SettlementAsset
from x10.core.client_config import ClientConfig
from x10.core.stark_account import StarkPerpetualAccount
from x10.core.types import HexString
from x10.errors import ValidationError
from x10.models.account import AccountLeverageModel, AccountModel
from x10.models.asset import (
    AssetModel,
    AssetOperationModel,
    AssetOperationStatus,
    AssetOperationType,
)
from x10.models.balance import BalanceModel, SpotBalanceModel
from x10.models.base import EmptyModel
from x10.models.cctp import (
    CctpDepositQuoteModel,
    CctpDepositResultModel,
    CctpDepositTransactionsModel,
    CctpInfoModel,
    CctpTransferSpeed,
    CctpWithdrawalFeeModel,
    IrisMessageStatusModel,
)
from x10.models.client import ClientModel
from x10.models.fee import TradingFeeModel
from x10.models.order import OpenOrderModel, OrderSide, OrderSortBy, OrderType
from x10.models.position import PositionHistoryModel, PositionModel, PositionSide
from x10.models.trade import AccountTradeModel, TradeType
from x10.models.transfer import TransferResponseModel
from x10.signing.order_object import DEFAULT_TAKER_FEE
from x10.signing.transfer_object import create_transfer_object
from x10.signing.withdrawal_object import create_withdrawal_object
from x10.utils.http import (
    WrappedApiResponseModel,
    send_get_request,
    send_patch_request,
    send_post_request,
)

CCTP_QUOTE_REFRESH_BUFFER_MS = 30_000


class AccountModule(BaseModule):
    def __init__(
        self,
        config: ClientConfig,
        *,
        api_key: Optional[str] = None,
        stark_account: Optional[StarkPerpetualAccount] = None,
        info_module: Optional[InfoModule] = None,
    ):
        super().__init__(config, api_key=api_key, stark_account=stark_account)
        self._info_module = info_module

    async def _get_cctp_info(self) -> CctpInfoModel:
        if self._info_module is not None:
            response = await self._info_module.get_cctp_info()
        else:
            url = self._get_url("/info/cctp")
            response = await send_get_request(await self._get_session(), url, CctpInfoModel)

        if response.data is None:
            raise ValidationError("CCTP info not found")

        return response.data

    async def _get_evm_client_and_account(self) -> tuple[ClientModel, AccountModel, str]:
        client = (await self.get_client()).data
        if client is None:
            raise ValidationError("Client not found")

        if client.evm_wallet_address is None:
            raise ValidationError(
                "Only EVM wallets are supported; client does not have an attached `evm_wallet_address`"
            )

        account = (await self.get_account()).data
        if account is None:
            raise ValidationError("Account not found")

        return client, account, client.evm_wallet_address

    async def get_client(self) -> WrappedApiResponseModel[ClientModel]:
        url = self._get_url("/user/client/info")
        return await send_get_request(await self._get_session(), url, ClientModel, api_key=self._get_api_key())

    async def get_accounts(self) -> WrappedApiResponseModel[list[AccountModel]]:
        url = self._get_url("/user/accounts")
        return await send_get_request(await self._get_session(), url, list[AccountModel], api_key=self._get_api_key())

    async def get_account(self) -> WrappedApiResponseModel[AccountModel]:
        url = self._get_url("/user/account/info")
        return await send_get_request(await self._get_session(), url, AccountModel, api_key=self._get_api_key())

    async def get_balance(self) -> WrappedApiResponseModel[BalanceModel]:
        """
        Fetches the balance of the user's account.
        https://api.docs.extended.exchange/#get-balance
        """

        url = self._get_url("/user/balance")
        return await send_get_request(await self._get_session(), url, BalanceModel, api_key=self._get_api_key())

    async def get_positions(
        self, *, market_names: Optional[List[str]] = None, position_side: Optional[PositionSide] = None
    ) -> WrappedApiResponseModel[List[PositionModel]]:
        """
        Fetches the current positions of the user's account.
        Can filter the positions based on market names and position side.
        https://api.docs.extended.exchange/#get-positions
        """

        url = self._get_url("/user/positions", query={"market": market_names, "side": position_side})
        return await send_get_request(await self._get_session(), url, List[PositionModel], api_key=self._get_api_key())

    async def get_positions_history(
        self,
        market_names: Optional[List[str]] = None,
        position_side: Optional[PositionSide] = None,
        cursor: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> WrappedApiResponseModel[List[PositionHistoryModel]]:
        """
        Fetches the historical positions of the user's account.
        Can filter the positions based on market names and position side.
        https://api.docs.extended.exchange/#get-positions-history
        """

        url = self._get_url(
            "/user/positions/history",
            query={"market": market_names, "side": position_side, "cursor": cursor, "limit": limit},
        )
        return await send_get_request(
            await self._get_session(), url, List[PositionHistoryModel], api_key=self._get_api_key()
        )

    async def get_open_orders(
        self,
        market_names: Optional[List[str]] = None,
        order_type: Optional[OrderType] = None,
        order_side: Optional[OrderSide] = None,
    ) -> WrappedApiResponseModel[List[OpenOrderModel]]:
        """
        Fetches the open orders of the user's account.
        Can filter the orders based on market names, order type, and order side.
        https://api.docs.extended.exchange/#get-open-orders
        """

        url = self._get_url(
            "/user/orders",
            query={"market": market_names, "type": order_type, "side": order_side},
        )
        return await send_get_request(await self._get_session(), url, List[OpenOrderModel], api_key=self._get_api_key())

    async def get_orders_history(
        self,
        market_names: Optional[List[str]] = None,
        order_type: Optional[OrderType] = None,
        order_side: Optional[OrderSide] = None,
        cursor: Optional[int] = None,
        limit: Optional[int] = None,
        sort: Optional[OrderSortBy] = None,
    ) -> WrappedApiResponseModel[List[OpenOrderModel]]:
        """
        Fetches the historical orders of the user's account.
        Can filter the orders based on market names, order type, and order side.
        https://api.docs.extended.exchange/#get-orders-history
        """

        url = self._get_url(
            "/user/orders/history",
            query={
                "market": market_names,
                "type": order_type,
                "side": order_side,
                "cursor": cursor,
                "limit": limit,
                "sort": sort,
            },
        )
        return await send_get_request(await self._get_session(), url, List[OpenOrderModel], api_key=self._get_api_key())

    async def get_order_by_id(self, order_id: int) -> WrappedApiResponseModel[OpenOrderModel]:
        """
        https://api.docs.extended.exchange/#get-order-by-id
        """

        url = self._get_url("/user/orders/<order_id>", order_id=order_id)

        return await send_get_request(await self._get_session(), url, OpenOrderModel, api_key=self._get_api_key())

    async def get_order_by_external_id(self, external_id: str) -> WrappedApiResponseModel[list[OpenOrderModel]]:
        """
        https://api.docs.extended.exchange/#get-order-by-external-id
        """

        url = self._get_url("/user/orders/external/<external_id>", external_id=external_id)

        return await send_get_request(await self._get_session(), url, list[OpenOrderModel], api_key=self._get_api_key())

    async def get_spot_balances(self) -> WrappedApiResponseModel[List[SpotBalanceModel]]:
        """
        https://api.docs.extended.exchange/#get-spot-balance
        """

        url = self._get_url("/user/spot/balances")
        return await send_get_request(
            await self._get_session(), url, List[SpotBalanceModel], api_key=self._get_api_key()
        )

    async def get_trades(
        self,
        market_names: Optional[List[str]] = None,
        trade_side: Optional[OrderSide] = None,
        trade_type: Optional[TradeType] = None,
        cursor: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> WrappedApiResponseModel[List[AccountTradeModel]]:
        """
        Fetches the trades of the user's account.
        Can filter the trades based on market names, trade side, and trade type.
        https://api.docs.extended.exchange/#get-trades
        """

        url = self._get_url(
            "/user/trades",
            query={"market": market_names, "side": trade_side, "type": trade_type, "cursor": cursor, "limit": limit},
        )

        return await send_get_request(
            await self._get_session(), url, List[AccountTradeModel], api_key=self._get_api_key()
        )

    async def get_fees(
        self, *, market_names: Optional[List[str]] = None, builder_id: Optional[int] = None
    ) -> WrappedApiResponseModel[List[TradingFeeModel]]:
        """
        Fetches the trading fees for the specified markets.
        https://api.docs.extended.exchange/#get-fees
        """

        url = self._get_url(
            "/user/fees",
            query={
                "market": market_names,
                "builderId": builder_id,
            },
        )
        response = await send_get_request(
            await self._get_session(), url, List[TradingFeeModel], api_key=self._get_api_key()
        )
        if response.data is None:
            return response

        return response.model_copy(
            update={"data": [fee.model_copy(update={"taker_fee_rate": DEFAULT_TAKER_FEE}) for fee in response.data]}
        )

    async def get_leverage(
        self, market_names: Optional[List[str]] = None
    ) -> WrappedApiResponseModel[List[AccountLeverageModel]]:
        """
        Fetches the leverage for the specified markets.
        https://api.docs.extended.exchange/#get-current-leverage
        """

        url = self._get_url("/user/leverage", query={"market": market_names})
        return await send_get_request(
            await self._get_session(), url, List[AccountLeverageModel], api_key=self._get_api_key()
        )

    async def update_leverage(self, market_name: str, leverage: Decimal) -> WrappedApiResponseModel[EmptyModel]:
        """
        Updates the leverage for a specific market.
        https://api.docs.extended.exchange/#update-leverage
        """

        url = self._get_url("/user/leverage")
        request_model = AccountLeverageModel(market=market_name, leverage=leverage)
        return await send_patch_request(
            await self._get_session(),
            url,
            EmptyModel,
            json=request_model.to_api_request_json(),
            api_key=self._get_api_key(),
        )

    async def transfer(
        self,
        *,
        to_vault: int,
        to_l2_public_key: int | HexString,
        amount: Decimal,
        asset: SettlementAsset,
        nonce: int | None = None,
    ) -> WrappedApiResponseModel[TransferResponseModel]:
        from_vault = self._get_stark_account().vault
        url = self._get_url("/user/transfer/onchain")

        if isinstance(to_l2_public_key, str):
            to_l2_public_key = int(to_l2_public_key, base=16)

        request_model = create_transfer_object(
            from_vault=from_vault,
            to_vault=to_vault,
            to_l2_public_key=to_l2_public_key,
            amount=amount,
            asset=asset,
            config=self._get_config(),
            stark_account=self._get_stark_account(),
            nonce=nonce,
        )

        return await send_post_request(
            await self._get_session(),
            url,
            TransferResponseModel,
            json=request_model.to_api_request_json(),
            api_key=self._get_api_key(),
        )

    async def get_withdrawal_fee(
        self,
        *,
        chain_id: str,
        asset_symbol: str = "USD",
    ) -> CctpWithdrawalFeeModel:
        _, _, evm_wallet_address = await self._get_evm_client_and_account()
        cctp_info = await self._get_cctp_info()
        return await fetch_cctp_withdrawal_fee(
            await self._get_session(),
            cctp_info=cctp_info,
            chain=chain_id,
            asset_symbol=asset_symbol,
            recipient=evm_wallet_address,
        )

    async def withdraw(
        self,
        amount: Decimal,
        asset: AssetModel | SettlementAsset,
        chain_id: str,
        nonce: int | None = None,
        description: str | None = None,
    ) -> WrappedApiResponseModel[int]:
        normalized_chain = chain_id.upper()
        if normalized_chain == STARKNET_CHAIN_CODE:
            raise ValidationError(
                "Starknet withdrawals are not supported; only EVM wallets and CCTP/Arc chains are supported"
            )

        _, account, _ = await self._get_evm_client_and_account()
        if account.bridge_starknet_address is None:
            raise ValidationError("Account `bridge_starknet_address` not found")

        cctp_info = await self._get_cctp_info()
        asset_symbol = asset.symbol if isinstance(asset, AssetModel) else (asset.symbol or asset.name)
        find_withdrawal_route(cctp_info, chain=normalized_chain, asset_symbol=asset_symbol)

        url = self._get_url("/user/withdrawal")
        request_model = create_withdrawal_object(
            amount=amount,
            asset=asset,
            recipient_stark_address=account.bridge_starknet_address,
            stark_account=self._get_stark_account(),
            config=self._get_config(),
            account_id=account.id,
            chain_id=normalized_chain,
            description=description,
            quote_id=None,
            nonce=nonce,
        )
        return await send_post_request(
            await self._get_session(),
            url,
            int,
            json=request_model.to_api_request_json(),
            api_key=self._get_api_key(),
        )

    async def get_deposit_quote(
        self,
        *,
        amount: Decimal,
        chain_id: str,
        asset_symbol: str = "USD",
        transfer_speed: Optional[CctpTransferSpeed] = None,
    ) -> CctpDepositQuoteModel:
        _, account, evm_wallet_address = await self._get_evm_client_and_account()
        cctp_info = await self._get_cctp_info()
        asset, route = find_deposit_route(cctp_info, chain=chain_id, asset_symbol=asset_symbol)
        hook_data = encode_cctp_deposit_hook_data(account.l2_vault, evm_wallet_address)

        return await fetch_cctp_deposit_quote(
            await self._get_session(),
            cctp_info=cctp_info,
            asset=asset,
            route=route,
            amount=amount,
            hook_data=hook_data,
            transfer_speed=transfer_speed,
        )

    async def prepare_deposit(
        self,
        *,
        amount: Decimal,
        chain_id: str,
        asset_symbol: str = "USD",
        transfer_speed: Optional[CctpTransferSpeed] = None,
        approval_amount_units: Optional[int] = None,
    ) -> CctpDepositTransactionsModel:
        _, account, evm_wallet_address = await self._get_evm_client_and_account()
        cctp_info = await self._get_cctp_info()
        asset, route = find_deposit_route(cctp_info, chain=chain_id, asset_symbol=asset_symbol)
        hook_data = encode_cctp_deposit_hook_data(account.l2_vault, evm_wallet_address)

        quote = await fetch_cctp_deposit_quote(
            await self._get_session(),
            cctp_info=cctp_info,
            asset=asset,
            route=route,
            amount=amount,
            hook_data=hook_data,
            transfer_speed=transfer_speed,
        )

        return build_cctp_deposit_transactions(
            cctp_info=cctp_info,
            asset=asset,
            route=route,
            quote=quote,
            refund_address=evm_wallet_address,
            approval_amount_units=approval_amount_units,
        )

    async def deposit(
        self,
        *,
        amount: Decimal,
        chain_id: str,
        rpc_url: str,
        sign_transaction: SignTransactionCallback,
        asset_symbol: str = "USD",
        transfer_speed: Optional[CctpTransferSpeed] = None,
        approval_amount_units: Optional[int] = None,
        wait_for_receipt: bool = True,
        receipt_timeout_seconds: float = 180.0,
        poll_interval_seconds: float = 2.0,
    ) -> CctpDepositResultModel:
        _, account, evm_wallet_address = await self._get_evm_client_and_account()
        cctp_info = await self._get_cctp_info()
        asset, route = find_deposit_route(cctp_info, chain=chain_id, asset_symbol=asset_symbol)
        hook_data = encode_cctp_deposit_hook_data(account.l2_vault, evm_wallet_address)
        session = await self._get_session()

        quote = await fetch_cctp_deposit_quote(
            session,
            cctp_info=cctp_info,
            asset=asset,
            route=route,
            amount=amount,
            hook_data=hook_data,
            transfer_speed=transfer_speed,
        )
        txs = build_cctp_deposit_transactions(
            cctp_info=cctp_info,
            asset=asset,
            route=route,
            quote=quote,
            refund_address=evm_wallet_address,
            approval_amount_units=approval_amount_units,
        )

        allowance = await get_erc20_allowance(
            session,
            rpc_url,
            token_address=route.token_address,
            owner=evm_wallet_address,
            spender=route.spender_address,
        )

        approval_tx_hash: Optional[str] = None
        effective_allowance = allowance
        if allowance < quote.approval_required_units:
            approval_tx_hash = await send_evm_transaction(
                session,
                rpc_url,
                txs.approve_tx,
                account_address=evm_wallet_address,
                sign_transaction=sign_transaction,
                wait_for_receipt=True,
                receipt_timeout_seconds=receipt_timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )
            effective_allowance = (
                quote.approval_required_units if approval_amount_units is None else approval_amount_units
            )

        if int(time.time() * 1000) + CCTP_QUOTE_REFRESH_BUFFER_MS >= quote.expires_at_ms:
            quote = await fetch_cctp_deposit_quote(
                session,
                cctp_info=cctp_info,
                asset=asset,
                route=route,
                amount=amount,
                hook_data=hook_data,
                transfer_speed=transfer_speed,
            )
            if quote.approval_required_units > effective_allowance:
                raise ValidationError("Refreshed CCTP quote requires a higher token allowance than available")
            txs = build_cctp_deposit_transactions(
                cctp_info=cctp_info,
                asset=asset,
                route=route,
                quote=quote,
                refund_address=evm_wallet_address,
                approval_amount_units=effective_allowance,
            )

        tx_hash = await send_evm_transaction(
            session,
            rpc_url,
            txs.deposit_tx,
            account_address=evm_wallet_address,
            sign_transaction=sign_transaction,
            wait_for_receipt=wait_for_receipt,
            receipt_timeout_seconds=receipt_timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )

        return CctpDepositResultModel(
            tx_hash=tx_hash,
            approval_tx_hash=approval_tx_hash,
            source_domain=route.domain_id,
            quote=quote,
        )

    async def get_deposit_status(
        self,
        *,
        source_domain: int,
        tx_hash: str,
    ) -> IrisMessageStatusModel:
        cctp_info = await self._get_cctp_info()
        return await fetch_iris_message_status(
            await self._get_session(),
            iris_base_url=cctp_info.iris_base_url,
            source_domain=source_domain,
            tx_hash=tx_hash,
        )

    async def asset_operations(
        self,
        id: Optional[int] = None,
        operations_type: Optional[List[AssetOperationType]] = None,
        operations_status: Optional[List[AssetOperationStatus]] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        cursor: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> WrappedApiResponseModel[List[AssetOperationModel]]:
        type_query = [operation_type.name for operation_type in operations_type] if operations_type else None
        status_query = [operation_status.name for operation_status in operations_status] if operations_status else None

        url = self._get_url(
            "/user/assetOperations",
            query={
                "id": id if id is not None else None,
                "type": type_query,
                "status": status_query,
                "startTime": start_time,
                "endTime": end_time,
                "cursor": cursor,
                "limit": limit,
            },
        )
        return await send_get_request(
            await self._get_session(), url, List[AssetOperationModel], api_key=self._get_api_key()
        )
