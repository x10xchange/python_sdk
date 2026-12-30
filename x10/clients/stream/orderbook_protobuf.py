from decimal import Decimal
from typing import Iterable, List

from x10.errors import NotSupportedError
from x10.models.http import StreamDataType
from x10.models.orderbook import (
    OrderbookFrameModel,
    OrderbookLevelModel,
    OrderbookLevelsUpdateModel,
)
from x10.proto.order_book_stream_pb2 import OrderBookFrame, OrderBookUpdate

_UPDATE_TYPES = {
    OrderBookUpdate.DELTA: StreamDataType.DELTA,
    OrderBookUpdate.SNAPSHOT: StreamDataType.SNAPSHOT,
}


def decode_orderbook_frame(data: str | bytes) -> OrderbookFrameModel:
    if isinstance(data, str):
        raise NotSupportedError("The server sent JSON: it does not support Protobuf order book streams")

    frame = OrderBookFrame.FromString(data)

    return OrderbookFrameModel(seq=frame.seq, updates=[_decode_update(update) for update in frame.updates])


def _decode_update(update: OrderBookUpdate) -> OrderbookLevelsUpdateModel:
    return OrderbookLevelsUpdateModel(
        market=update.market,
        type=_UPDATE_TYPES[update.type],
        ts=update.ts,
        bids=_decode_levels(update.bid_prices, update.bid_sizes, update),
        asks=_decode_levels(update.ask_prices, update.ask_sizes, update),
    )


def _decode_levels(
    price_differences: Iterable[int], sizes: Iterable[int], update: OrderBookUpdate
) -> List[OrderbookLevelModel]:
    levels = []
    price = 0

    for price_difference, size in zip(price_differences, sizes, strict=True):
        price += price_difference
        levels.append(
            OrderbookLevelModel(
                price=Decimal(price).scaleb(update.price_exponent),
                size=Decimal(size).scaleb(update.size_exponent),
            )
        )

    return levels
