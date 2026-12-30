from typing import Callable, Dict, List, Optional, Type

from x10.clients.stream.orderbook_protobuf import decode_orderbook_frame
from x10.clients.stream.stream_connection import StreamConnection, StreamMsgResponseType
from x10.models.account import AccountStreamDataModel
from x10.models.candle import CandleInterval, CandleModel, CandleType
from x10.models.funding_rate import FundingRateModel
from x10.models.http import WrappedStreamResponseModel
from x10.models.orderbook import OrderbookFrameModel, OrderbookUpdateModel
from x10.models.trade import PublicTradeModel
from x10.utils.http import UrlQueryParam, get_url


class StreamClient:
    """
    Extended Stream (WebSocket) Client.
    """

    __api_url: str
    __close_timeout: float | None = None

    def __init__(self, *, api_url: str, close_timeout: float | None = None):
        super().__init__()

        self.__api_url = api_url
        self.__close_timeout = close_timeout

    def subscribe_to_orderbooks(self, market_name: Optional[str] = None, depth: int | None = None):
        """
        https://api.docs.extended.exchange/#orderbooks-stream
        """
        if depth and depth != 1:
            raise ValueError("Depth must be either `1` or `None`")

        url = self.__get_url("/orderbooks/<market?>", market=market_name, query={"depth": depth})
        return self.__connect(url, WrappedStreamResponseModel[OrderbookUpdateModel])

    def subscribe_to_orderbooks_protobuf(self, market_name: Optional[str] = None, depth: int | None = None):
        """
        Same updates as `subscribe_to_orderbooks` in much smaller messages. Each message is a frame of one or more
        updates to apply in order, and holds the total size of each level instead of the change.
        """
        if depth and depth != 1:
            raise ValueError("Depth must be either `1` or `None`")

        url = self.__get_url("/orderbooks/<market?>", market=market_name, query={"depth": depth, "format": "protobuf"})
        return self.__connect(url, OrderbookFrameModel, decode=decode_orderbook_frame)

    def subscribe_to_public_trades(self, market_name: Optional[str] = None):
        """
        https://api.docs.extended.exchange/#trades-stream
        """

        url = self.__get_url("/publicTrades/<market?>", market=market_name)
        return self.__connect(url, WrappedStreamResponseModel[List[PublicTradeModel]])

    def subscribe_to_funding_rates(self, market_name: Optional[str] = None):
        """
        https://api.docs.extended.exchange/#funding-rates-stream
        """

        url = self.__get_url("/funding/<market?>", market=market_name)
        return self.__connect(url, WrappedStreamResponseModel[FundingRateModel])

    def subscribe_to_candles(self, market_name: str, candle_type: CandleType, interval: CandleInterval):
        """
        https://api.docs.extended.exchange/#candles-stream
        """

        url = self.__get_url(
            "/candles/<market>/<candle_type>",
            market=market_name,
            candle_type=candle_type,
            query={
                "interval": interval,
            },
        )
        return self.__connect(url, WrappedStreamResponseModel[List[CandleModel]])

    def subscribe_to_account_updates(self, api_key: str):
        """
        https://api.docs.extended.exchange/#account-updates-stream
        """

        url = self.__get_url("/account")
        return self.__connect(url, WrappedStreamResponseModel[AccountStreamDataModel], api_key)

    def __get_url(self, path: str, *, query: Optional[Dict[str, UrlQueryParam]] = None, **path_params) -> str:
        return get_url(f"{self.__api_url}{path}", query=query, **path_params)

    def __connect(
        self,
        stream_url: str,
        msg_model_class: Type[StreamMsgResponseType],
        api_key: Optional[str] = None,
        decode: Callable[[str | bytes], StreamMsgResponseType] | None = None,
    ) -> StreamConnection[StreamMsgResponseType]:
        return StreamConnection(
            stream_url=stream_url,
            msg_model_class=msg_model_class,
            api_key=api_key,
            close_timeout=self.__close_timeout,
            decode=decode,
        )
