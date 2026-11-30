"""Клиент внешнего сервиса курсов валют.

В FOUNDEX сумма инвестиций хранится в долларах, а инвестору можно показать её в сомах, рублях или евро.
Курс берётся у внешнего сервиса. Если сервис упал или ответил ошибкой, API возвращает 502,
если не ответил вовремя — 504.
"""
import httpx

RATES_URL = "https://open.er-api.com/v6/latest/USD"


class RatesError(Exception):
    """Сервис курсов вернул ошибку или непонятный ответ."""


class RatesTimeout(RatesError):
    """Сервис курсов не ответил вовремя."""


class RatesClient:
    SUPPORTED = {"KGS", "RUB", "EUR", "KZT", "USD"}

    def __init__(self, url: str = RATES_URL, timeout: float = 3.0):
        self.url = url
        self.timeout = timeout

    def usd_to(self, currency: str) -> float:
        if currency == "USD":
            return 1.0
        try:
            response = httpx.get(self.url, timeout=self.timeout)
            response.raise_for_status()
            rate = response.json()["rates"][currency]
        except httpx.TimeoutException as exc:
            raise RatesTimeout(str(exc)) from exc
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            raise RatesError(str(exc)) from exc
        return float(rate)


def get_rates_client() -> RatesClient:
    return RatesClient()
