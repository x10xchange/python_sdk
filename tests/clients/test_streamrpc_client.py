import asyncio
import json

import pytest
import websockets
from hamcrest import assert_that, equal_to
from websockets import WebSocketServer


def get_url_from_server(server: WebSocketServer):
    host, port = server.sockets[0].getsockname()  # type: ignore[index]
    return f"ws://{host}:{port}"


@pytest.mark.asyncio
async def test_candle_stream():
    from tests.fixtures.candle import create_candle_stream_rpc_message
    from x10.clients.streamrpc.streamrpc_client import StreamRpcClient
    from x10.clients.streamrpc.subscription_params import CandlesParams

    message_model = create_candle_stream_rpc_message()
    received_messages: asyncio.Queue = asyncio.Queue()

    async def subscription_handler(msg):
        await received_messages.put(msg)

    async def mock_server(websocket):
        subscribe_msg_raw = await websocket.recv()
        subscribe_msg = json.loads(subscribe_msg_raw)

        assert_that(subscribe_msg["method"], equal_to("subscribe"))

        await websocket.send(
            json.dumps(
                {
                    "id": subscribe_msg["id"],
                    "result": {"subscription": message_model.subscription},
                }
            )
        )

        await websocket.send(json.dumps(message_model.to_api_request_json()))

        unsubscribe_msg_raw = await websocket.recv()
        unsubscribe_msg = json.loads(unsubscribe_msg_raw)

        assert_that(unsubscribe_msg["method"], equal_to("unsubscribe"))

        await websocket.send(
            json.dumps(
                {
                    "id": unsubscribe_msg["id"],
                    "result": {"method": "unsubscribe", "status": "OK"},
                }
            )
        )

    async with websockets.serve(mock_server, "127.0.0.1", 0) as server:
        client = StreamRpcClient(api_url=get_url_from_server(server))
        await client.connect()

        subscription_params = CandlesParams(candle_type="last", market="BTC-USD", interval="PT1M")
        subscription_id = await client.subscribe(params=subscription_params, handler=subscription_handler)

        msg = await asyncio.wait_for(received_messages.get(), timeout=5)

        await client.unsubscribe(topic_id=subscription_id)
        await client.close()

    assert_that(
        msg.to_api_request_json(),
        equal_to(
            {
                "type": "CANDLES",
                "data": [
                    {"o": "3458.64", "l": "3399.07", "h": "3476.89", "c": "3414.85", "v": "3.938", "T": 1721106000000}
                ],
                "error": None,
                "ts": 1721283121979,
                "seq": 1,
                "subscription": "candles.last.BTC-USD.PT1M",
            }
        ),
    )


@pytest.mark.asyncio
async def test_resubscribe_after_reconnect():
    from tests.fixtures.candle import create_candle_stream_rpc_message
    from x10.clients.streamrpc.streamrpc_client import StreamRpcClient
    from x10.clients.streamrpc.subscription_params import CandlesParams

    message_model = create_candle_stream_rpc_message()
    received_messages: asyncio.Queue = asyncio.Queue()
    reconnected_topics: asyncio.Queue = asyncio.Queue()
    connections_count = 0

    async def subscription_handler(msg):
        await received_messages.put(msg)

    async def on_reconnect(topics):
        await reconnected_topics.put(topics)

    async def mock_server(websocket):
        nonlocal connections_count
        connections_count += 1

        subscribe_msg = json.loads(await websocket.recv())

        assert_that(subscribe_msg["method"], equal_to("subscribe"))

        await websocket.send(
            json.dumps({"id": subscribe_msg["id"], "result": {"subscription": message_model.subscription}})
        )
        await websocket.send(json.dumps(message_model.to_api_request_json()))

        if connections_count == 1:
            await websocket.close(code=1011)
        else:
            await websocket.wait_closed()

    async with websockets.serve(mock_server, "127.0.0.1", 0) as server:
        async with StreamRpcClient(api_url=get_url_from_server(server), on_reconnect=on_reconnect) as client:
            subscription_params = CandlesParams(candle_type="last", market="BTC-USD", interval="PT1M")
            subscription_id = await client.subscribe(params=subscription_params, handler=subscription_handler)

            await asyncio.wait_for(received_messages.get(), timeout=5)
            await asyncio.wait_for(received_messages.get(), timeout=5)
            topics = await asyncio.wait_for(reconnected_topics.get(), timeout=5)

    assert_that(connections_count, equal_to(2))
    assert_that(topics, equal_to([subscription_id]))
