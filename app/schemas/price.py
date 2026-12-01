from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.core.types import Ticker


class PriceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: Ticker
    price: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    timestamp: int = Field(ge=0, description="UNIX seconds UTC: time the price was received")

    @field_serializer("price", return_type=str)
    def serialize_price(self, price: Decimal) -> str:
        return format(price, ".8f")
