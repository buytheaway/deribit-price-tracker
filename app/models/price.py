from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, Identity, Index, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Price(Base):
    __tablename__ = "prices"
    __table_args__ = (
        CheckConstraint("ticker IN ('btc_usd', 'eth_usd')", name="ck_prices_ticker"),
        CheckConstraint("price > 0 AND price < 1000000000000", name="ck_prices_price"),
        CheckConstraint("timestamp >= 0", name="ck_prices_timestamp"),
        Index("ix_prices_ticker_timestamp", "ticker", "timestamp"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(16), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    timestamp: Mapped[int] = mapped_column(BigInteger, nullable=False)
