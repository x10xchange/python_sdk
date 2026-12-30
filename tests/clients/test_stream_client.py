import pytest
import websockets
from hamcrest import assert_that, equal_to
from websockets import WebSocketServer


def get_url_from_server(server: WebSocketServer):
    host, port = server.sockets[0].getsockname()  # type: ignore[index]
    return f"ws://{host}:{port}"


def serve_message(message):
    async def _serve_message(websocket):
        await websocket.send(message)

    return _serve_message


@pytest.mark.asyncio
async def test_orderbook_stream(create_orderbook_message):
    from x10.clients.stream import StreamClient

    message_model = create_orderbook_message()

    async with websockets.serve(serve_message(message_model.model_dump_json()), "127.0.0.1", 0) as server:
        stream_client = StreamClient(api_url=get_url_from_server(server))
        stream = await stream_client.subscribe_to_orderbooks()
        msg = await stream.recv()
        await stream.close()

        assert_that(
            msg.to_api_request_json(),
            equal_to(
                {
                    "type": "SNAPSHOT",
                    "data": {
                        "m": message_model.data.market,
                        "b": [{"q": "0.008", "p": "43547.00"}, {"q": "0.007000", "p": "43548.00"}],
                        "a": [{"q": "0.008", "p": "43546.00"}],
                    },
                    "error": None,
                    "ts": 1704798222748,
                    "seq": 570,
                }
            ),
        )


@pytest.mark.asyncio
async def test_orderbook_protobuf_stream():
    from x10.clients.stream import StreamClient

    paths = []

    async def serve_frame(websocket):
        paths.append(websocket.path)
        # Same bytes as in the server's wire format test
        await websocket.send(bytes.fromhex("08071211" "0a0141" "1805" "2001" "3203d20101" "3a0302ac02"))

    async with websockets.serve(serve_frame, "127.0.0.1", 0) as server:
        stream_client = StreamClient(api_url=get_url_from_server(server))
        async with stream_client.subscribe_to_orderbooks_protobuf("BTC-USD", depth=1) as stream:
            frame = await stream.recv()

    assert_that(paths, equal_to(["/orderbooks/BTC-USD?depth=1&format=protobuf"]))
    assert_that(
        frame.to_api_request_json(),
        equal_to(
            {
                "seq": 7,
                "updates": [
                    {
                        "market": "A",
                        "type": "DELTA",
                        "ts": 5,
                        "bids": [{"price": "10.5", "size": "2"}, {"price": "10.4", "size": "300"}],
                        "asks": [],
                    }
                ],
            }
        ),
    )


@pytest.mark.asyncio
async def test_orderbook_protobuf_stream_from_server_without_protobuf(create_orderbook_message):
    from x10.clients.stream import StreamClient
    from x10.errors import NotSupportedError

    message = create_orderbook_message().model_dump_json()

    async with websockets.serve(serve_message(message), "127.0.0.1", 0) as server:
        stream_client = StreamClient(api_url=get_url_from_server(server))
        async with stream_client.subscribe_to_orderbooks_protobuf() as stream:
            with pytest.raises(NotSupportedError):
                await stream.recv()


@pytest.mark.asyncio
async def test_account_update_trade_stream(create_account_update_trade_message):
    from x10.clients.stream import StreamClient

    api_key = "dummy_api_key"
    message_model = create_account_update_trade_message()

    async with websockets.serve(serve_message(message_model.model_dump_json()), "127.0.0.1", 0) as server:
        stream_client = StreamClient(api_url=get_url_from_server(server))
        stream = await stream_client.subscribe_to_account_updates(api_key)
        msg = await stream.recv()
        await stream.close()

        assert_that(
            msg.to_api_request_json(),
            equal_to(
                {
                    "type": "TRADE",
                    "data": {
                        "orders": None,
                        "positions": None,
                        "trades": [
                            {
                                "id": 1811328331296018432,
                                "accountId": 3004,
                                "market": "BTC-USD",
                                "orderId": 1811328331287359488,
                                "side": "BUY",
                                "price": "58249.8000000000000000",
                                "qty": "0.0010000000000000",
                                "value": "58.2498000000000000",
                                "fee": "0.0291240000000000",
                                "isTaker": True,
                                "tradeType": "TRADE",
                                "createdTime": 1720689301691,
                            }
                        ],
                        "balance": None,
                        "spotBalances": None,
                    },
                    "error": None,
                    "ts": 1704798222748,
                    "seq": 570,
                }
            ),
        )


@pytest.mark.asyncio
async def test_account_update_stream_with_unexpected_type(create_account_update_unknown_message):
    from x10.clients.stream import StreamClient

    api_key = "dummy_api_key"
    message_model = create_account_update_unknown_message()

    async with websockets.serve(serve_message(message_model.model_dump_json()), "127.0.0.1", 0) as server:
        stream_client = StreamClient(api_url=get_url_from_server(server))
        stream = await stream_client.subscribe_to_account_updates(api_key)
        msg = await stream.recv()
        await stream.close()

        assert_that(
            msg.to_api_request_json(),
            equal_to(
                {
                    "type": "UNKNOWN",
                    "data": None,
                    "error": None,
                    "ts": 1704798222748,
                    "seq": 570,
                }
            ),
        )


@pytest.mark.asyncio
async def test_candle_stream():
    from tests.fixtures.candle import create_candle_stream_message
    from x10.clients.stream import StreamClient

    message_model = create_candle_stream_message()

    async with websockets.serve(serve_message(message_model.model_dump_json()), "127.0.0.1", 0) as server:
        stream_client = StreamClient(api_url=get_url_from_server(server))
        stream = await stream_client.subscribe_to_candles("ETH-USD", "trades", "PT1M")
        msg = await stream.recv()
        await stream.close()

        assert_that(
            msg.to_api_request_json(),
            equal_to(
                {
                    "type": None,
                    "data": [
                        {
                            "o": "3458.64",
                            "l": "3399.07",
                            "h": "3476.89",
                            "c": "3414.85",
                            "v": "3.938",
                            "T": 1721106000000,
                        }
                    ],
                    "error": None,
                    "ts": 1721283121979,
                    "seq": 1,
                }
            ),
        )
