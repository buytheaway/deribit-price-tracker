import json
import time
from decimal import Decimal
from types import TracebackType

import aiohttp

from app.core.types import PriceObservation, Ticker


class DeribitError(Exception):
    """A permanent upstream error: retrying the same request is not justified."""


class DeribitTemporaryError(DeribitError):
    """Connection, timeout, rate limit or explicitly transient upstream failure."""


class DeribitInvalidResponse(DeribitError):
    pass


def _reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


class DeribitClient:
    # Documented rate limits, retry, settlement, maintenance and internal server errors.
    _temporary_rpc_codes = frozenset(
        {10028, 10040, 10041, 10047, 10066, 11051, 11056, 11094, 13025, 13028, 13503}
    )

    def __init__(self, base_url: str, timeout_seconds: float = 10) -> None:
        self._url = f"{base_url.rstrip('/')}/public/get_index_price"
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "DeribitClient":
        if self._session is not None:
            raise RuntimeError("DeribitClient is already open")
        self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def get_index_price(self, ticker: Ticker) -> PriceObservation:
        ticker = Ticker(ticker)
        if self._session is None:
            raise RuntimeError("Use DeribitClient as an async context manager")
        try:
            async with self._session.get(
                self._url, params={"index_name": ticker.value}, allow_redirects=False
            ) as response:
                if response.status in {408, 425, 429} or 500 <= response.status <= 599:
                    raise DeribitTemporaryError(f"Deribit HTTP {response.status}")
                if response.status != 200:
                    raise DeribitError(f"Deribit HTTP {response.status}")
                body = await response.text()
                received_at = int(time.time())
        except aiohttp.ClientSSLError as exc:
            raise DeribitError("Deribit TLS validation failed") from exc
        except (TimeoutError, aiohttp.ClientConnectionError, aiohttp.ClientPayloadError) as exc:
            raise DeribitTemporaryError("Deribit request failed temporarily") from exc
        except (aiohttp.ClientError, UnicodeError) as exc:
            raise DeribitInvalidResponse("Cannot read Deribit response") from exc

        try:
            payload = json.loads(body, parse_float=Decimal, parse_constant=_reject_constant)
        except (ValueError, RecursionError) as exc:
            raise DeribitInvalidResponse("Deribit returned invalid JSON") from exc
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            raise DeribitInvalidResponse("Invalid JSON-RPC envelope")
        if "error" in payload:
            error = payload["error"]
            if not isinstance(error, dict) or type(error.get("code")) is not int:
                raise DeribitInvalidResponse("Invalid JSON-RPC error")
            code = error["code"]
            error_class = (
                DeribitTemporaryError if code in self._temporary_rpc_codes else DeribitError
            )
            raise error_class(f"Deribit JSON-RPC error {code}")
        result = payload.get("result")
        if not isinstance(result, dict):
            raise DeribitInvalidResponse("Missing result object")
        raw_price = result.get("index_price")
        if type(raw_price) not in {int, Decimal}:
            raise DeribitInvalidResponse("index_price must be a JSON number")
        price = Decimal(raw_price)
        if not price.is_finite() or not 0 < price < Decimal("1000000000000"):
            raise DeribitInvalidResponse("index_price is outside the supported numeric range")
        return PriceObservation(ticker=ticker, price=price, timestamp=received_at)
