from types import TracebackType
from typing import AsyncIterator, Callable, Generic, Optional, Type, TypeVar

import websockets
from websockets.legacy.client import WebSocketClientProtocol
from websockets.legacy.client import connect as ws_connect

from x10.models.base import X10BaseModel
from x10.utils.http import USER_AGENT, RequestHeader
from x10.utils.log import get_logger

LOGGER = get_logger(__name__)

StreamMsgResponseType = TypeVar("StreamMsgResponseType", bound=X10BaseModel)


class StreamConnection(Generic[StreamMsgResponseType]):
    __stream_url: str
    __api_key: Optional[str]
    __close_timeout: float | None = None
    __decode: Callable[[str | bytes], StreamMsgResponseType]

    __websocket: Optional[WebSocketClientProtocol]

    def __init__(
        self,
        *,
        stream_url: str,
        msg_model_class: Type[StreamMsgResponseType],
        api_key: Optional[str],
        close_timeout: float | None = None,
        decode: Callable[[str | bytes], StreamMsgResponseType] | None = None,
    ):
        super().__init__()

        self.__stream_url = stream_url
        self.__api_key = api_key
        self.__close_timeout = close_timeout
        self.__decode = decode or msg_model_class.model_validate_json

        self.__websocket = None

    async def send(self, data):
        assert self.__websocket is not None
        await self.__websocket.send(data)

    async def recv(self) -> StreamMsgResponseType:
        assert self.__websocket is not None
        return await self.__receive()

    async def close(self):
        assert self.__websocket is not None

        if not self.__websocket.closed:
            await self.__websocket.close()

        LOGGER.debug("Stream closed: %s", self.__stream_url)

    @property
    def closed(self):
        assert self.__websocket is not None

        return self.__websocket.closed

    def __aiter__(self) -> AsyncIterator[StreamMsgResponseType]:
        return self

    async def __anext__(self) -> StreamMsgResponseType:
        assert self.__websocket is not None

        if self.__websocket.closed:
            raise StopAsyncIteration

        try:
            return await self.__receive()
        except websockets.ConnectionClosed:
            raise StopAsyncIteration from None

    async def __receive(self) -> StreamMsgResponseType:
        assert self.__websocket is not None

        data = await self.__websocket.recv()

        return self.__decode(data)

    def __await__(self):
        return self.__await_impl__().__await__()

    async def __aenter__(self):
        # Calls `self.__await__()` implicitly
        return await self

    async def __aexit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_value: Optional[BaseException],
        traceback: Optional[TracebackType],
    ):
        await self.close()

    async def __await_impl__(self):
        await self.__connect()
        return self

    async def __connect(self):
        extra_headers: dict[str, str] = {
            RequestHeader.USER_AGENT: USER_AGENT,
        }

        if self.__api_key is not None:
            extra_headers[RequestHeader.API_KEY] = self.__api_key

        self.__websocket = await ws_connect(
            self.__stream_url,
            extra_headers=extra_headers,
            close_timeout=self.__close_timeout,
        )

        LOGGER.debug("Connected to stream: %s", self.__stream_url)
