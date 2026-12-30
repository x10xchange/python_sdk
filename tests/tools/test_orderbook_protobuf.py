import asyncio
import dataclasses
from decimal import Decimal

import pytest
import websockets
from hamcrest import assert_that, equal_to, none

from x10.config import TESTNET_CONFIG
from x10.proto.order_book_stream_pb2 import OrderBookFrame, OrderBookUpdate
from x10.tools.orderbook import ImpactDetails, OrderBook, OrderBookEntry

# Bids 100.5 x 1.25, 100 x 2 and asks 101 x 3, 101.5 x 4
SNAPSHOT = OrderBookUpdate(
    market="BTC-USD",
    type=OrderBookUpdate.SNAPSHOT,
    price_exponent=-1,
    size_exponent=-2,
    bid_prices=[1005, -5],
    bid_sizes=[125, 200],
    ask_prices=[1010, 5],
    ask_sizes=[300, 400],
)


def delta(**levels) -> OrderBookUpdate:
    return OrderBookUpdate(market="BTC-USD", type=OrderBookUpdate.DELTA, **levels)


async def follow(frames: list[list[OrderBookUpdate]], best_bids: int) -> tuple[OrderBook, list[OrderBookEntry | None]]:
    received: asyncio.Queue[OrderBookEntry | None] = asyncio.Queue()

    async def serve_frames(websocket):
        for seq, updates in enumerate(frames, start=1):
            await websocket.send(OrderBookFrame(seq=seq, updates=updates).SerializeToString())
        await websocket.wait_closed()

    async with websockets.serve(serve_frames, "127.0.0.1", 0) as server:
        host, port = server.sockets[0].getsockname()  # type: ignore[index]
        config = dataclasses.replace(
            TESTNET_CONFIG,
            endpoints=dataclasses.replace(TESTNET_CONFIG.endpoints, stream_url=f"ws://{host}:{port}"),
        )
        orderbook = await OrderBook.create(
            config, market_name="BTC-USD", best_bid_change_callback=received.put, protobuf=True, start=True
        )
        changes = [await asyncio.wait_for(received.get(), timeout=5) for _ in range(best_bids)]
        await orderbook.close()

    return orderbook, changes


def entry(price: str, amount: str) -> OrderBookEntry:
    return OrderBookEntry(price=Decimal(price), amount=Decimal(amount))


@pytest.mark.asyncio
async def test_delta_replaces_the_size_of_a_level():
    orderbook, best_bids = await follow([[SNAPSHOT], [delta(bid_prices=[1005], bid_sizes=[7], price_exponent=-1)]], 2)

    assert_that(best_bids, equal_to([entry("100.5", "1.25"), entry("100.5", "7")]))
    assert_that(orderbook.best_ask(), equal_to(entry("101", "3")))


@pytest.mark.asyncio
async def test_updates_of_a_frame_are_applied_in_order():
    remove_best = delta(bid_prices=[1005], bid_sizes=[0], price_exponent=-1)
    remove_unknown_and_add = delta(bid_prices=[102, -3], bid_sizes=[0, 9])

    orderbook, best_bids = await follow([[SNAPSHOT, remove_best, remove_unknown_and_add]], 2)

    assert_that(best_bids, equal_to([entry("100.5", "1.25"), entry("100", "2")]))
    assert_that(
        orderbook.calculate_price_impact_qty(Decimal("11"), "SELL"),
        equal_to(ImpactDetails(price=Decimal("1091") / 11, amount=Decimal("11"))),
    )


@pytest.mark.asyncio
async def test_snapshot_replaces_the_book():
    smaller = OrderBookUpdate(market="BTC-USD", type=OrderBookUpdate.SNAPSHOT, bid_prices=[99], bid_sizes=[1])

    orderbook, best_bids = await follow([[SNAPSHOT], [smaller]], 2)

    assert_that(best_bids, equal_to([entry("100.5", "1.25"), entry("99", "1")]))
    assert_that(orderbook.best_ask(), none())
