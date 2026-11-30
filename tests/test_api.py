"""Позитивные и негативные тесты FOUNDEX API и обработки ошибок (404, 400, 409, 422, 500, 502, 504)."""
import httpx
import pytest

from app.main import app, get_store
from app.rates import RatesClient, RatesError, RatesTimeout

positive = pytest.mark.positive
negative = pytest.mark.negative

NEW = {
    "name": "MedBot",
    "hook": "Телеграм-бот, который записывает пациентов к врачу без звонков",
    "category": "AI",
    "stage": "MVP",
    "team_size": 3,
    "amount_usd": 30000,
}


class TestList:
    @positive
    def test_list_returns_all(self, client):
        """LIST возвращает 200 и все 5 стартапов каталога."""
        r = client.get("/startups")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 5
        assert len(data["items"]) == 5
        assert {"id", "name", "hook", "category", "stage", "team_size", "amount_usd"} <= set(data["items"][0])

    @positive
    def test_list_filter_category(self, client):
        """Фильтр по категории оставляет только стартапы этой категории."""
        r = client.get("/startups", params={"category": "FinTech"})
        assert r.status_code == 200
        assert [s["name"] for s in r.json()["items"]] == ["PayNomad"]

    @positive
    def test_list_filter_stage_and_amount(self, client):
        """Фильтры по стадии и диапазону суммы работают вместе."""
        r = client.get("/startups", params={"min_amount": 20000, "max_amount": 70000})
        assert {s["name"] for s in r.json()["items"]} == {"EduAI", "PayNomad", "BusKG"}
        r = client.get("/startups", params={"stage": "Revenue"})
        assert [s["name"] for s in r.json()["items"]] == ["BusKG"]

    @positive
    def test_list_search(self, client):
        """Поиск находит стартап по слову из Hook без учёта регистра."""
        r = client.get("/startups", params={"search": "МАРШРУТКА"})
        assert [s["name"] for s in r.json()["items"]] == ["BusKG"]

    @positive
    def test_list_pagination(self, client):
        """limit и offset отдают нужную страницу, total не меняется."""
        r = client.get("/startups", params={"limit": 2, "offset": 2})
        data = r.json()
        assert data["total"] == 5
        assert [s["id"] for s in data["items"]] == [3, 4]

    @positive
    def test_list_empty_result(self, client):
        """Если ничего не найдено, приходит 200 и пустой список, а не ошибка."""
        r = client.get("/startups", params={"search": "космос"})
        assert r.status_code == 200
        assert r.json() == {"total": 0, "limit": 10, "offset": 0, "items": []}

    @negative
    def test_list_unknown_category(self, client):
        """Неизвестная категория: 422."""
        assert client.get("/startups", params={"category": "Games"}).status_code == 422

    @negative
    def test_list_bad_limit(self, client):
        """limit вне диапазона 1..50: 422."""
        assert client.get("/startups", params={"limit": 0}).status_code == 422
        assert client.get("/startups", params={"limit": 500}).status_code == 422

    @negative
    def test_list_min_greater_than_max(self, client):
        """min_amount больше max_amount: 400 с понятным сообщением."""
        r = client.get("/startups", params={"min_amount": 100000, "max_amount": 10})
        assert r.status_code == 400
        assert "min_amount" in r.json()["detail"]

    @negative
    def test_list_amount_not_number(self, client):
        """Сумма текстом вместо числа: 422."""
        assert client.get("/startups", params={"min_amount": "много"}).status_code == 422


class TestDetail:
    @positive
    def test_detail_ok(self, client):
        """DETAIL возвращает 200 и данные нужного стартапа."""
        r = client.get("/startups/1")
        assert r.status_code == 200
        assert r.json()["name"] == "EduAI"
        assert r.json()["amount_usd"] == 25000

    @negative
    def test_detail_not_found(self, client):
        """Несуществующий id: 404 и текст «Стартап не найден»."""
        r = client.get("/startups/999")
        assert r.status_code == 404
        assert r.json() == {"detail": "Стартап не найден"}

    @negative
    def test_detail_id_zero(self, client):
        """id = 0 или отрицательный: 422."""
        assert client.get("/startups/0").status_code == 422
        assert client.get("/startups/-5").status_code == 422

    @negative
    def test_detail_id_not_number(self, client):
        """id текстом: 422."""
        assert client.get("/startups/abc").status_code == 422

    @negative
    def test_unknown_route(self, client):
        """Несуществующий адрес: 404."""
        assert client.get("/investors").status_code == 404

    @negative
    def test_wrong_method(self, client):
        """Неподдерживаемый метод (PATCH): 405."""
        assert client.patch("/startups/1", json={}).status_code == 405


class TestCreate:
    @positive
    def test_create_ok(self, client):
        """Создание: 201, у стартапа появляется id, его видно в LIST и DETAIL."""
        r = client.post("/startups", json=NEW)
        assert r.status_code == 201
        new_id = r.json()["id"]
        assert new_id == 6
        assert client.get(f"/startups/{new_id}").json()["name"] == "MedBot"
        assert client.get("/startups").json()["total"] == 6

    @positive
    def test_create_trims_spaces(self, client):
        """Пробелы по краям названия и Hook обрезаются."""
        r = client.post("/startups", json={**NEW, "name": "  MedBot  "})
        assert r.json()["name"] == "MedBot"

    @negative
    def test_create_duplicate_name(self, client):
        """Название уже занято (без учёта регистра): 409."""
        r = client.post("/startups", json={**NEW, "name": "eduai"})
        assert r.status_code == 409

    @negative
    def test_create_missing_field(self, client):
        """Нет обязательного поля hook: 422, в ответе указано поле."""
        data = dict(NEW); data.pop("hook")
        r = client.post("/startups", json=data)
        assert r.status_code == 422
        assert r.json()["detail"][0]["loc"][-1] == "hook"

    @negative
    def test_create_negative_amount(self, client):
        """Сумма 0 или меньше: 422."""
        assert client.post("/startups", json={**NEW, "amount_usd": 0}).status_code == 422

    @negative
    def test_create_bad_category(self, client):
        """Категория не из списка: 422."""
        assert client.post("/startups", json={**NEW, "category": "Games"}).status_code == 422

    @negative
    def test_create_blank_name(self, client):
        """Название из одних пробелов: 422."""
        assert client.post("/startups", json={**NEW, "name": "     "}).status_code == 422

    @negative
    def test_create_short_hook(self, client):
        """Слишком короткий Hook (меньше 10 символов): 422."""
        assert client.post("/startups", json={**NEW, "hook": "Бот"}).status_code == 422

    @negative
    def test_create_wrong_type(self, client):
        """team_size строкой вместо числа: 422."""
        assert client.post("/startups", json={**NEW, "team_size": "три"}).status_code == 422

    @negative
    def test_create_not_json(self, client):
        """Тело запроса не JSON: 422."""
        r = client.post("/startups", content="name=MedBot", headers={"Content-Type": "application/json"})
        assert r.status_code == 422


class TestUpdateDelete:
    @positive
    def test_update_ok(self, client):
        """Изменение: 200, новые данные сохраняются."""
        r = client.put("/startups/2", json={**NEW, "name": "PayNomad", "stage": "MVP"})
        assert r.status_code == 200
        assert client.get("/startups/2").json()["stage"] == "MVP"

    @negative
    def test_update_not_found(self, client):
        """Изменение несуществующего стартапа: 404."""
        assert client.put("/startups/999", json=NEW).status_code == 404

    @positive
    def test_delete_ok(self, client):
        """Удаление: 204, после этого DETAIL отдаёт 404."""
        assert client.delete("/startups/4").status_code == 204
        assert client.get("/startups/4").status_code == 404
        assert client.get("/startups").json()["total"] == 4

    @negative
    def test_delete_twice(self, client):
        """Повторное удаление того же стартапа: 404."""
        client.delete("/startups/4")
        assert client.delete("/startups/4").status_code == 404


class TestServerErrors:
    @positive
    def test_funding_ok(self, client):
        """Сумма в сомах считается по курсу внешнего сервиса: 200."""
        r = client.get("/startups/1/funding", params={"currency": "kgs"})
        assert r.status_code == 200
        assert r.json() == {"startup_id": 1, "amount_usd": 25000, "currency": "KGS",
                            "rate": 87.5, "amount": 2187500.0}

    @negative
    def test_funding_unsupported_currency(self, client):
        """Неподдерживаемая валюта: 400."""
        assert client.get("/startups/1/funding", params={"currency": "JPY"}).status_code == 400

    @negative
    def test_funding_startup_not_found(self, client):
        """Курс запрашивается для несуществующего стартапа: 404."""
        assert client.get("/startups/999/funding").status_code == 404

    @negative
    def test_502_when_rates_service_fails(self, client, rates):
        """Внешний сервис курсов вернул ошибку: 502 Bad Gateway."""
        rates.error = RatesError("upstream 500")
        r = client.get("/startups/1/funding")
        assert r.status_code == 502
        assert r.json() == {"detail": "Сервис курсов валют недоступен"}

    @negative
    def test_504_when_rates_service_timeout(self, client, rates):
        """Внешний сервис курсов не ответил вовремя: 504 Gateway Timeout."""
        rates.error = RatesTimeout("timeout")
        r = client.get("/startups/1/funding")
        assert r.status_code == 504

    @negative
    def test_500_hides_traceback(self, client):
        """Непредвиденная ошибка на сервере: 500 и короткий ответ без трассировки."""
        def broken_store():
            raise RuntimeError("database is on fire")
        app.dependency_overrides[get_store] = broken_store
        r = client.get("/startups")
        assert r.status_code == 500
        assert r.json() == {"detail": "Внутренняя ошибка сервера"}
        assert "database" not in r.text

    @positive
    def test_health(self, client):
        """Служебный адрес /health отвечает 200."""
        assert client.get("/health").json() == {"status": "ok"}

    @positive
    def test_docs_available(self, client):
        """Документация OpenAPI доступна и описывает LIST и DETAIL."""
        assert client.get("/docs").status_code == 200
        paths = client.get("/openapi.json").json()["paths"]
        assert "/startups" in paths and "/startups/{startup_id}" in paths


class TestRatesClient:
    """Модульные тесты клиента курсов: настоящий httpx с подменённым ответом сервера."""

    @positive
    def test_rates_ok(self, monkeypatch):
        """Сервис ответил 200 с курсами: клиент возвращает нужный курс."""
        monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(
            200, json={"rates": {"KGS": 87.4}}, request=httpx.Request("GET", "https://x")))
        assert RatesClient().usd_to("KGS") == 87.4

    @negative
    def test_rates_http_500(self, monkeypatch):
        """Сервис ответил 500: клиент поднимает RatesError (API превратит его в 502)."""
        monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(
            500, request=httpx.Request("GET", "https://x")))
        with pytest.raises(RatesError):
            RatesClient().usd_to("KGS")

    @negative
    def test_rates_timeout(self, monkeypatch):
        """Сервис не ответил: клиент поднимает RatesTimeout (API превратит его в 504)."""
        def slow(*a, **k):
            raise httpx.ReadTimeout("slow")
        monkeypatch.setattr(httpx, "get", slow)
        with pytest.raises(RatesTimeout):
            RatesClient().usd_to("KGS")

    @negative
    def test_rates_broken_json(self, monkeypatch):
        """Сервис ответил без нужной валюты: RatesError, а не падение сервера."""
        monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(
            200, json={"result": "error"}, request=httpx.Request("GET", "https://x")))
        with pytest.raises(RatesError):
            RatesClient().usd_to("KGS")
