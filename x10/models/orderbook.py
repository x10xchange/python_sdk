from decimal import Decimal
from typing import List

from pydantic import AliasChoices, Field

from x10.models.base import X10BaseModel
from x10.models.http import StreamDataType


class OrderbookQuantityModel(X10BaseModel):
    qty: Decimal = Field(validation_alias=AliasChoices("qty", "q"), serialization_alias="q")
    price: Decimal = Field(validation_alias=AliasChoices("price", "p"), serialization_alias="p")


class OrderbookUpdateModel(X10BaseModel):
    market: str = Field(validation_alias=AliasChoices("market", "m"), serialization_alias="m")
    bid: List[OrderbookQuantityModel] = Field(validation_alias=AliasChoices("bid", "b"), serialization_alias="b")
    ask: List[OrderbookQuantityModel] = Field(validation_alias=AliasChoices("ask", "a"), serialization_alias="a")


class OrderbookLevelModel(X10BaseModel):
    """
    `size` is the total resting at the price, unlike `OrderbookQuantityModel.qty`, which is a change in stream deltas.
    """

    price: Decimal
    size: Decimal


class OrderbookLevelsUpdateModel(X10BaseModel):
    """
    A `SNAPSHOT` replaces the whole book. A `DELTA` replaces the listed levels, and removes those with `size` 0.
    """

    market: str
    type: StreamDataType
    ts: int
    bids: List[OrderbookLevelModel]
    asks: List[OrderbookLevelModel]


class OrderbookFrameModel(X10BaseModel):
    seq: int
    updates: List[OrderbookLevelsUpdateModel]
