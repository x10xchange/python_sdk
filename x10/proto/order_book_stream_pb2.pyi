from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Iterable as _Iterable, Mapping as _Mapping, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class OrderBookFrame(_message.Message):
    __slots__ = ("seq", "updates")
    SEQ_FIELD_NUMBER: _ClassVar[int]
    UPDATES_FIELD_NUMBER: _ClassVar[int]
    seq: int
    updates: _containers.RepeatedCompositeFieldContainer[OrderBookUpdate]
    def __init__(self, seq: _Optional[int] = ..., updates: _Optional[_Iterable[_Union[OrderBookUpdate, _Mapping]]] = ...) -> None: ...

class OrderBookUpdate(_message.Message):
    __slots__ = ("market", "type", "ts", "price_exponent", "size_exponent", "bid_prices", "bid_sizes", "ask_prices", "ask_sizes")
    class Type(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        DELTA: _ClassVar[OrderBookUpdate.Type]
        SNAPSHOT: _ClassVar[OrderBookUpdate.Type]
    DELTA: OrderBookUpdate.Type
    SNAPSHOT: OrderBookUpdate.Type
    MARKET_FIELD_NUMBER: _ClassVar[int]
    TYPE_FIELD_NUMBER: _ClassVar[int]
    TS_FIELD_NUMBER: _ClassVar[int]
    PRICE_EXPONENT_FIELD_NUMBER: _ClassVar[int]
    SIZE_EXPONENT_FIELD_NUMBER: _ClassVar[int]
    BID_PRICES_FIELD_NUMBER: _ClassVar[int]
    BID_SIZES_FIELD_NUMBER: _ClassVar[int]
    ASK_PRICES_FIELD_NUMBER: _ClassVar[int]
    ASK_SIZES_FIELD_NUMBER: _ClassVar[int]
    market: str
    type: OrderBookUpdate.Type
    ts: int
    price_exponent: int
    size_exponent: int
    bid_prices: _containers.RepeatedScalarFieldContainer[int]
    bid_sizes: _containers.RepeatedScalarFieldContainer[int]
    ask_prices: _containers.RepeatedScalarFieldContainer[int]
    ask_sizes: _containers.RepeatedScalarFieldContainer[int]
    def __init__(self, market: _Optional[str] = ..., type: _Optional[_Union[OrderBookUpdate.Type, str]] = ..., ts: _Optional[int] = ..., price_exponent: _Optional[int] = ..., size_exponent: _Optional[int] = ..., bid_prices: _Optional[_Iterable[int]] = ..., bid_sizes: _Optional[_Iterable[int]] = ..., ask_prices: _Optional[_Iterable[int]] = ..., ask_sizes: _Optional[_Iterable[int]] = ...) -> None: ...
