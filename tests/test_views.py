import json
from datetime import datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from src import views

SETTINGS = {"user_currencies": ["USD", "EUR"], "user_stocks": ["AAPL"]}


def make_response(payload: Any = None, json_error: Exception | None = None) -> MagicMock:
    response = MagicMock()
    response.json.return_value = payload
    if json_error is not None:
        response.json.side_effect = json_error
    return response


def make_main_transactions() -> pd.DataFrame:
    rows = [
        ("30.11.2021 23:59:59", "OK", "*1111", -999.0, "Старое", "Старая операция"),
        ("01.12.2021 00:00:00", "OK", "*1111", -1200.0, "Супермаркеты", "Магазин 1"),
        ("05.12.2021 10:00:00", "OK", "*1111", -300.5, "Аптеки", "Аптека"),
        ("10.12.2021 11:00:00", "OK", "*2222", -700.0, "Супермаркеты", "Магазин 2"),
        ("11.12.2021 12:00:00", "OK", "*2222", 500.0, "Пополнения", "Пополнение"),
        ("12.12.2021 13:00:00", "FAILED", "*1111", -500.0, "Развлечения", "Кино"),
        ("15.12.2021 14:00:00", "OK", "*3333", 200.0, "Бонусы", "Кешбэк"),
        ("20.12.2021 15:00:00", "OK", "*1111", -99.5, None, None),
        ("21.12.2021 12:00:00", "OK", "*2222", -50.0, "Кафе", "Обед"),
        ("21.12.2021 23:59:59", "OK", None, -400.0, "Такси", "Поездка"),
        ("22.12.2021 00:00:00", "OK", "*1111", -9999.0, "Супермаркеты", "Будущее"),
        ("02.12.2021 09:00:00", "OK", "нет цифр", -5000.0, "Другое", "Без карты"),
    ]
    columns = ["Дата операции", "Статус", "Номер карты", "Сумма платежа", "Категория", "Описание"]
    return pd.DataFrame(rows, columns=columns)


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        (6, "Доброе утро"),
        (11, "Доброе утро"),
        (12, "Добрый день"),
        (17, "Добрый день"),
        (18, "Добрый вечер"),
        (22, "Добрый вечер"),
        (23, "Доброй ночи"),
        (5, "Доброй ночи"),
    ],
)
def test_get_greeting(hour: int, expected: str) -> None:
    """Приветствие соответствует временному интервалу."""
    assert views.get_greeting(datetime(2024, 1, 1, hour, 0)) == expected


@patch("src.views.requests.get")
def test_fetch_json_success(mock_get: MagicMock) -> None:
    """Успешный запрос возвращает разобранный JSON."""
    mock_get.return_value = make_response({"ok": True})

    result = views._fetch_json("https://example.test", params={"a": "1"})

    assert result == {"ok": True}
    mock_get.assert_called_once_with(
        "https://example.test",
        params={"a": "1"},
        headers=views.REQUEST_HEADERS,
        timeout=views.REQUEST_TIMEOUT,
    )


@patch("src.views.requests.get", side_effect=requests.ConnectionError("нет связи"))
def test_fetch_json_request_error(mock_get: MagicMock) -> None:
    """Сетевая ошибка перехватывается и возвращает None."""
    assert views._fetch_json("https://example.test") is None
    mock_get.assert_called_once()


@patch("src.views.requests.get")
def test_fetch_json_invalid_json(mock_get: MagicMock) -> None:
    """Ошибка разбора JSON перехватывается и возвращает None."""
    mock_get.return_value = make_response(json_error=ValueError("плохой json"))

    assert views._fetch_json("https://example.test") is None


@patch("src.views.requests.get")
def test_fetch_json_http_error(mock_get: MagicMock) -> None:
    """HTTP-ошибка перехватывается и возвращает None."""
    response = make_response({})
    response.raise_for_status.side_effect = requests.HTTPError("500")
    mock_get.return_value = response

    assert views._fetch_json("https://example.test") is None


def test_extract_cbr_rates_invalid_shapes() -> None:
    """Некорректные ответы ЦБ не ломают разбор."""
    assert views._extract_cbr_rates(None) == {}
    assert views._extract_cbr_rates({}) == {}
    assert views._extract_cbr_rates({"Valute": "строка"}) == {}


def test_extract_cbr_rates_skips_bad_items() -> None:
    """Некорректные и нулевые значения валют пропускаются."""
    payload = {
        "Valute": {
            "BAD": "не словарь",
            "USD": {"Value": "abc", "Nominal": 1},
            "EUR": {"Value": 90},
            "CNY": {"Value": 10, "Nominal": 0},
            "GBP": {"Value": -5, "Nominal": 1},
            "JPY": {"Value": 100, "Nominal": 10},
        }
    }

    assert views._extract_cbr_rates(payload) == {"EUR": 90.0, "JPY": 10.0}


def test_extract_fallback_rates_invalid_shapes() -> None:
    """Некорректные ответы резервного API не ломают разбор."""
    assert views._extract_fallback_rates(None) == {}
    assert views._extract_fallback_rates({}) == {}
    assert views._extract_fallback_rates({"rates": "строка"}) == {}
    assert views._extract_fallback_rates({"rates": {"USD": 1}}) == {}
    assert views._extract_fallback_rates({"rates": {"RUB": 0}}) == {}
    assert views._extract_fallback_rates({"rates": {"RUB": "abc"}}) == {}


def test_extract_fallback_rates_valid() -> None:
    """Курсы пересчитываются к рублю, нечисловые значения пропускаются."""
    payload = {"rates": {"RUB": 80.0, "USD": 1.0, "GBP": 0.8, "EUR": "abc", "BAD": 0}}

    result = views._extract_fallback_rates(payload)

    assert result == {"RUB": 1.0, "USD": 80.0, "GBP": 100.0}


def test_extract_yahoo_price_invalid_shapes() -> None:
    """Некорректные ответы Yahoo Finance возвращают None."""
    assert views._extract_yahoo_price(None) is None
    assert views._extract_yahoo_price({}) is None
    assert views._extract_yahoo_price({"chart": "bad"}) is None
    assert views._extract_yahoo_price({"chart": {"result": "bad"}}) is None
    assert views._extract_yahoo_price({"chart": {"result": []}}) is None
    assert views._extract_yahoo_price({"chart": {"result": ["bad"]}}) is None
    assert views._extract_yahoo_price({"chart": {"result": [{}]}}) is None


def test_extract_yahoo_price_from_meta() -> None:
    """Цена берется из regularMarketPrice."""
    payload = {"chart": {"result": [{"meta": {"regularMarketPrice": "150.5"}}]}}

    assert views._extract_yahoo_price(payload) == 150.5


def test_extract_yahoo_price_bad_meta_and_bad_indicators() -> None:
    """Некорректные данные meta и indicators возвращают None."""
    payload = {"chart": {"result": [{"meta": {"regularMarketPrice": "abc"}, "indicators": "bad"}]}}
    assert views._extract_yahoo_price(payload) is None

    payload = {"chart": {"result": [{"meta": {"regularMarketPrice": 0}, "indicators": {}}]}}
    assert views._extract_yahoo_price(payload) is None

    payload = {
        "chart": {
            "result": [
                {
                    "meta": {},
                    "indicators": {"quote": "bad"},
                }
            ]
        }
    }
    assert views._extract_yahoo_price(payload) is None

    payload = {"chart": {"result": [{"indicators": {"quote": []}}]}}
    assert views._extract_yahoo_price(payload) is None


def test_extract_yahoo_price_from_close_prices() -> None:
    """Если meta пуста, цена берется из последнего корректного close."""
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {"regularMarketPrice": None},
                    "indicators": {"quote": [{"close": [None, "abc", 10.5, 11.2]}]},
                }
            ]
        }
    }

    assert views._extract_yahoo_price(payload) == 11.2


def test_extract_yahoo_price_no_valid_close() -> None:
    """Если в close нет валидных цен, возвращается None."""
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {},
                    "indicators": {"quote": [{"close": [None, "abc"]}]},
                }
            ]
        }
    }

    assert views._extract_yahoo_price(payload) is None


def test_get_currency_rates_empty() -> None:
    """Пустой список валют не требует запросов к API."""
    with patch("src.views._fetch_json") as mock_fetch:
        assert views.get_currency_rates([]) == []
        mock_fetch.assert_not_called()


@patch("src.views._fetch_json")
def test_get_currency_rates_from_cbr(mock_fetch: MagicMock) -> None:
    """Курсы валют берутся из ответа ЦБ РФ."""
    mock_fetch.return_value = {
        "Valute": {
            "USD": {"Value": 81.904, "Nominal": 1},
            "EUR": {"Value": 87.5963, "Nominal": 1},
        }
    }

    result = views.get_currency_rates(["usd", " EUR ", "", "RUB"])

    assert result == [
        {"currency": "USD", "rate": 81.9},
        {"currency": "EUR", "rate": 87.6},
        {"currency": "RUB", "rate": 1.0},
    ]
    mock_fetch.assert_called_once_with(views.CURRENCY_API_URL)


@patch("src.views._fetch_json")
def test_get_currency_rates_uses_fallback_api(mock_fetch: MagicMock) -> None:
    """При недоступности ЦБ используется резервный API, запрос к нему один."""
    fallback_payload = {"rates": {"RUB": 80.0, "USD": 1.0, "GBP": 0.8, "EUR": 0.9}}

    def fake_fetch(url: str, params: dict[str, str] | None = None) -> Any:
        if url == views.CURRENCY_API_URL:
            return None
        return fallback_payload

    mock_fetch.side_effect = fake_fetch

    result = views.get_currency_rates(["USD", "GBP", "EUR"])

    assert result == [
        {"currency": "USD", "rate": 80.0},
        {"currency": "GBP", "rate": 100.0},
        {"currency": "EUR", "rate": 88.89},
    ]
    assert mock_fetch.call_count == 2


@patch("src.views._fetch_json", return_value=None)
def test_get_currency_rates_uses_saved_fallback_and_skips_unknown(
    mock_fetch: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """При отказе API используются сохраненные курсы, неизвестные валюты пропускаются."""
    monkeypatch.setattr(views, "FALLBACK_CURRENCY_RATES", {"USD": 81.9, "XXX": 0.0})

    result = views.get_currency_rates(["USD", "XXX", "ZZZ"])

    assert result == [{"currency": "USD", "rate": 81.9}]
    assert mock_fetch.call_count == 2


@patch("src.views._fetch_json", return_value=None)
def test_get_currency_rates_skips_when_fallback_is_zero(
    mock_fetch: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Нулевой резервный курс не попадает в ответ."""
    monkeypatch.setattr(views, "FALLBACK_CURRENCY_RATES", {"USD": 0.0})

    assert views.get_currency_rates(["USD"]) == []
    assert mock_fetch.call_count == 2


def test_get_stock_prices_empty() -> None:
    """Пустой список акций не требует запросов к API."""
    with patch("src.views._fetch_json") as mock_fetch:
        assert views.get_stock_prices([]) == []
        mock_fetch.assert_not_called()


@patch("src.views._fetch_json")
def test_get_stock_prices_primary_success(mock_fetch: MagicMock) -> None:
    """Цены акций берутся из основного адреса Yahoo Finance."""
    mock_fetch.return_value = {"chart": {"result": [{"meta": {"regularMarketPrice": 345.678}}]}}

    result = views.get_stock_prices(["aapl", " "])

    assert result == [{"stock": "aapl", "price": 345.68}]
    mock_fetch.assert_called_once_with(
        views.STOCK_API_URL.format(symbol="aapl"),
        params={"range": "1d", "interval": "1d"},
    )


@patch("src.views._fetch_json")
def test_get_stock_prices_uses_secondary_url(mock_fetch: MagicMock) -> None:
    """При ошибке основного адреса используется резервный адрес Yahoo Finance."""

    def fake_fetch(url: str, params: dict[str, str] | None = None) -> Any:
        if url.startswith("https://query1.finance.yahoo.com"):
            return None
        return {"chart": {"result": [{"meta": {"regularMarketPrice": 200.0}}]}}

    mock_fetch.side_effect = fake_fetch

    result = views.get_stock_prices(["MSFT"])

    assert result == [{"stock": "MSFT", "price": 200.0}]
    assert mock_fetch.call_count == 2


@patch("src.views._fetch_json", return_value=None)
def test_get_stock_prices_uses_saved_fallback_and_skips_unknown(
    mock_fetch: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """При отказе API используются сохраненные цены, неизвестные тикеры пропускаются."""
    monkeypatch.setattr(views, "FALLBACK_STOCK_PRICES", {"AAPL": 345.67, "ZERO": 0.0})

    result = views.get_stock_prices(["AAPL", "ZERO", "UNKNOWN"])

    assert result == [{"stock": "AAPL", "price": 345.67}]
    assert mock_fetch.call_count == 6


def test_safe_text() -> None:
    """Пустые и NaN-значения превращаются в пустую строку."""
    assert views._safe_text(None) == ""
    assert views._safe_text(float("nan")) == ""
    assert views._safe_text([1, 2]) == "[1, 2]"
    assert views._safe_text("Текст") == "Текст"
    assert views._safe_text(123) == "123"


def test_filter_period_without_date_column() -> None:
    """Без колонки даты период пуст, но служебная колонка добавляется."""
    frame = pd.DataFrame({"Статус": ["OK"], "Сумма платежа": [-100.0]})
    result = views._filter_period(frame, datetime(2024, 1, 1), datetime(2024, 1, 31))

    assert result.empty
    assert "_operation_date" in result.columns


def test_filter_period_all_dates_and_bounds() -> None:
    """Фильтр учитывает статус, границы периода и отсутствие начала периода."""
    frame = pd.DataFrame(
        {
            "Дата операции": [
                "31.12.2023 23:59:59",
                "01.01.2024 00:00:00",
                "31.01.2024 23:59:59",
                "01.02.2024 00:00:00",
                "не дата",
            ],
            "Статус": ["OK", "OK", "OK", "OK", "OK"],
            "Сумма платежа": [-1.0, -2.0, -3.0, -4.0, -5.0],
        }
    )

    bounded = views._filter_period(frame, datetime(2024, 1, 1), datetime(2024, 1, 31, 23, 59, 59))
    assert list(bounded["Сумма платежа"]) == [-2.0, -3.0]

    all_dates = views._filter_period(frame, None, datetime(2024, 1, 31, 23, 59, 59))
    assert list(all_dates["Сумма платежа"]) == [-1.0, -2.0, -3.0]


def test_filled_categories_without_column() -> None:
    """Без колонки категории все операции относятся к «Остальное»."""
    frame = pd.DataFrame({"Сумма": [1, 2]}, index=[10, 20])
    result = views._filled_categories(frame)

    assert list(result) == ["Остальное", "Остальное"]
    assert list(result.index) == [10, 20]


def test_filled_categories_replaces_nan() -> None:
    """Пропуски в категориях заменяются на «Остальное»."""
    frame = pd.DataFrame({"Категория": ["Аптеки", None, "Такси"]})
    result = views._filled_categories(frame)

    assert list(result) == ["Аптеки", "Остальное", "Такси"]


@patch("src.views.get_stock_prices", return_value=[{"stock": "AAPL", "price": 345.67}])
@patch("src.views.get_currency_rates", return_value=[{"currency": "USD", "rate": 81.9}])
@patch("src.views.load_user_settings", return_value=SETTINGS)
@patch("src.views.load_transactions")
def test_main_loads_data_and_returns_required_json(
    mock_load_transactions: MagicMock,
    mock_load_settings: MagicMock,
    mock_rates: MagicMock,
    mock_stocks: MagicMock,
) -> None:
    """Главная функция страницы «Главная» формирует полный JSON-ответ."""
    mock_load_transactions.return_value = make_main_transactions()

    result = json.loads(views.main("2021-12-21 12:00:00"))

    assert result["greeting"] == "Добрый день"
    assert result["cards"] == [
        {"last_digits": "1111", "total_spent": 1600.0, "cashback": 16.0},
        {"last_digits": "2222", "total_spent": 750.0, "cashback": 7.5},
        {"last_digits": "3333", "total_spent": 0.0, "cashback": 0.0},
    ]
    amounts = [item["amount"] for item in result["top_transactions"]]
    assert amounts == [500.0, 200.0, -50.0, -99.5, -300.5]
    assert amounts == sorted(amounts, reverse=True)
    assert len(result["top_transactions"]) == 5
    assert result["top_transactions"][2] == {
        "date": "21.12.2021",
        "amount": -50.0,
        "category": "Кафе",
        "description": "Обед",
    }
    assert result["top_transactions"][3] == {
        "date": "20.12.2021",
        "amount": -99.5,
        "category": "",
        "description": "",
    }
    assert result["currency_rates"] == [{"currency": "USD", "rate": 81.9}]
    assert result["stock_prices"] == [{"stock": "AAPL", "price": 345.67}]
    mock_load_transactions.assert_called_once_with()
    mock_load_settings.assert_called_once_with()
    mock_rates.assert_called_once_with(["USD", "EUR"])
    mock_stocks.assert_called_once_with(["AAPL"])


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_main_accepts_injected_data(mock_rates: MagicMock, mock_stocks: MagicMock) -> None:
    """В main можно передать готовые транзакции и настройки."""
    result = json.loads(
        views.main("2021-12-21 00:00:00", transactions=make_main_transactions(), settings=SETTINGS)
    )

    assert result["greeting"] == "Доброй ночи"
    assert len(result["top_transactions"]) == 5
    mock_rates.assert_called_once_with(["USD", "EUR"])
    mock_stocks.assert_called_once_with(["AAPL"])


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_main_empty_period(mock_rates: MagicMock, mock_stocks: MagicMock) -> None:
    """Если за период нет операций, списки карт и транзакций пустые."""
    empty = pd.DataFrame(columns=["Дата операции", "Статус", "Номер карты", "Сумма платежа"])
    result = json.loads(views.main("2021-12-21 12:00:00", transactions=empty, settings={}))

    assert result["cards"] == []
    assert result["top_transactions"] == []
    assert result["currency_rates"] == []
    assert result["stock_prices"] == []


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_main_period_without_required_columns(mock_rates: MagicMock, mock_stocks: MagicMock) -> None:
    """Неполные данные не ломают страницу: блоки карт и транзакций пустые."""
    frame = pd.DataFrame({"Дата операции": ["01.12.2021 10:00:00"], "Статус": ["OK"]})

    result = json.loads(views.main("2021-12-21 12:00:00", transactions=frame, settings={}))

    assert result["cards"] == []
    assert result["top_transactions"] == []


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_main_ignores_non_numeric_amounts_and_missing_cards(
    mock_rates: MagicMock,
    mock_stocks: MagicMock,
) -> None:
    """Нечисловые суммы и операции без карты не попадают в ответ."""
    frame = pd.DataFrame(
        {
            "Дата операции": ["01.12.2021 10:00:00", "02.12.2021 10:00:00"],
            "Статус": ["OK", "OK"],
            "Номер карты": [None, "*4444"],
            "Сумма платежа": [-100.0, "abc"],
            "Категория": ["Аптеки", "Аптеки"],
            "Описание": ["Аптека", "Аптека"],
        }
    )

    result = json.loads(views.main("2021-12-21 12:00:00", transactions=frame, settings={}))

    assert result["cards"] == [{"last_digits": "4444", "total_spent": 0.0, "cashback": 0.0}]
    assert result["top_transactions"] == [
        {
            "date": "01.12.2021",
            "amount": -100.0,
            "category": "Аптеки",
            "description": "Аптека",
        }
    ]


def test_period_start_ranges() -> None:
    """Начало периода рассчитывается для недели, месяца, года и всех данных."""
    moment = datetime(2021, 12, 22, 15, 30)
    assert views._period_start(moment, "W") == datetime(2021, 12, 20)
    assert views._period_start(moment, "ww") == datetime(2021, 12, 20)
    assert views._period_start(moment, "M") == datetime(2021, 12, 1)
    assert views._period_start(moment, "mm") == datetime(2021, 12, 1)
    assert views._period_start(moment, "Y") == datetime(2021, 1, 1)
    assert views._period_start(moment, "yy") == datetime(2021, 1, 1)
    assert views._period_start(moment, "ALL") is None
    assert views._period_start(moment, "allall") is None
    with pytest.raises(ValueError, match="Неподдерживаемый период"):
        views._period_start(moment, "Q")


def make_events_transactions() -> pd.DataFrame:
    rows: list[tuple[str, str, float, Any]] = [
        ("10.12.2021 12:00:00", "OK", -1000.4, "Кат1"),
        ("10.12.2021 12:00:00", "OK", -900.4, "Кат2"),
        ("10.12.2021 12:00:00", "OK", -800.4, "Кат3"),
        ("10.12.2021 12:00:00", "OK", -700.4, "Кат4"),
        ("10.12.2021 12:00:00", "OK", -600.4, "Кат5"),
        ("10.12.2021 12:00:00", "OK", -500.4, "Кат6"),
        ("10.12.2021 12:00:00", "OK", -400.4, "Кат7"),
        ("10.12.2021 12:00:00", "OK", -300.4, "Кат8"),
        ("10.12.2021 12:00:00", "OK", -200.4, "Кат9"),
        ("10.12.2021 12:00:00", "OK", -100.4, "Кат10"),
        ("10.12.2021 12:00:00", "OK", -50.4, "Остальное"),
        ("10.12.2021 12:00:00", "OK", -77.7, None),
        ("10.12.2021 12:00:00", "OK", -250.6, "Наличные"),
        ("10.12.2021 12:00:00", "OK", -500.4, "Переводы"),
        ("10.12.2021 12:00:00", "OK", -9999.0, "Кат1"),
        ("11.12.2021 12:00:00", "OK", 1000.4, "Зарплата"),
        ("11.12.2021 12:00:00", "OK", 200.6, "Кэшбэк"),
        ("11.12.2021 12:00:00", "OK", 50.4, "Пополнения"),
        ("11.12.2021 12:00:00", "OK", 500.4, "Зарплата"),
        ("11.12.2021 12:00:00", "OK", 10.4, None),
    ]
    frame = pd.DataFrame(rows, columns=["Дата операции", "Статус", "Сумма платежа", "Категория"])
    frame.loc[frame["Сумма платежа"] == -9999.0, "Статус"] = "FAILED"
    return frame


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_events_page_groups_rounds_and_sorts(mock_rates: MagicMock, mock_stocks: MagicMock) -> None:
    """События корректно группируют расходы, поступления, переводы и наличные."""
    result = json.loads(
        views.events_page("2021-12-21", transactions=make_events_transactions(), settings=SETTINGS)
    )

    assert result["expenses"]["total_amount"] == 6383
    assert result["expenses"]["main"] == [
        {"category": "Кат1", "amount": 1000},
        {"category": "Кат2", "amount": 900},
        {"category": "Кат3", "amount": 800},
        {"category": "Кат4", "amount": 700},
        {"category": "Кат5", "amount": 600},
        {"category": "Кат6", "amount": 500},
        {"category": "Кат7", "amount": 400},
        {"category": "Остальное", "amount": 729},
    ]
    assert result["expenses"]["transfers_and_cash"] == [
        {"category": "Переводы", "amount": 500},
        {"category": "Наличные", "amount": 251},
    ]
    assert result["income"]["total_amount"] == 1762
    assert result["income"]["main"] == [
        {"category": "Зарплата", "amount": 1501},
        {"category": "Кэшбэк", "amount": 201},
        {"category": "Пополнения", "amount": 50},
        {"category": "Остальное", "amount": 10},
    ]
    assert result["currency_rates"] == []
    assert result["stock_prices"] == []
    mock_rates.assert_called_once_with(SETTINGS["user_currencies"])
    mock_stocks.assert_called_once_with(SETTINGS["user_stocks"])


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
@patch("src.views.load_user_settings", return_value=SETTINGS)
@patch("src.views.load_transactions")
def test_events_page_loads_data_by_default(
    mock_load_transactions: MagicMock,
    mock_load_settings: MagicMock,
    mock_rates: MagicMock,
    mock_stocks: MagicMock,
) -> None:
    """Без явной передачи данных страница загружает их сама."""
    mock_load_transactions.return_value = make_events_transactions()

    result = json.loads(views.events_page("2021-12-21"))

    assert result["expenses"]["total_amount"] == 6383
    mock_load_transactions.assert_called_once_with()
    mock_load_settings.assert_called_once_with()


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_events_page_periods(mock_rates: MagicMock, mock_stocks: MagicMock) -> None:
    """Периоды W, M, Y и ALL ограничивают данные правильными датами."""
    frame = pd.DataFrame(
        [
            ("21.12.2021 10:00:00", "OK", -10.0, "Вторник"),
            ("20.12.2021 10:00:00", "OK", -100.0, "Неделя"),
            ("01.12.2021 10:00:00", "OK", -1000.0, "Месяц"),
            ("15.01.2021 10:00:00", "OK", -10000.0, "Год"),
            ("01.06.2020 10:00:00", "OK", -100000.0, "Все"),
            ("22.12.2021 10:00:00", "OK", -777.0, "После даты"),
        ],
        columns=["Дата операции", "Статус", "Сумма платежа", "Категория"],
    )

    expected = {"W": 110, "M": 1110, "Y": 11110, "ALL": 111110}
    for period, total in expected.items():
        response = json.loads(views.events_page("2021-12-21", period, transactions=frame, settings={}))
        assert response["expenses"]["total_amount"] == total


def test_events_page_invalid_period() -> None:
    """Неподдерживаемый период вызывает ValueError."""
    frame = pd.DataFrame(columns=["Дата операции", "Статус", "Сумма платежа", "Категория"])
    with pytest.raises(ValueError, match="Неподдерживаемый период"):
        views.events_page("2021-12-21", "Q", transactions=frame, settings={})


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_events_page_empty_period(mock_rates: MagicMock, mock_stocks: MagicMock) -> None:
    """Если в периоде нет операций, возвращаются нулевые блоки."""
    frame = pd.DataFrame(
        {"Дата операции": ["21.12.2021 10:00:00"], "Статус": ["OK"], "Сумма платежа": [-100.0]}
    )
    result = json.loads(views.events_page("2020-01-01", transactions=frame, settings={}))

    assert result["expenses"] == {"total_amount": 0, "main": [], "transfers_and_cash": []}
    assert result["income"] == {"total_amount": 0, "main": []}


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_events_page_period_without_amount_column(mock_rates: MagicMock, mock_stocks: MagicMock) -> None:
    """Без колонки суммы блоки расходов и поступлений остаются пустыми."""
    frame = pd.DataFrame({"Дата операции": ["21.12.2021 10:00:00"], "Статус": ["OK"]})

    result = json.loads(views.events_page("2021-12-21", transactions=frame, settings={}))

    assert result["expenses"]["total_amount"] == 0
    assert result["income"]["total_amount"] == 0


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_events_page_only_income_and_missing_category_column(
    mock_rates: MagicMock,
    mock_stocks: MagicMock,
) -> None:
    """При наличии только поступлений и без категории они попадают в «Остальное»."""
    frame = pd.DataFrame(
        {"Дата операции": ["21.12.2021 10:00:00"], "Статус": ["OK"], "Сумма платежа": [100.0]}
    )

    result = json.loads(views.events_page("2021-12-21", transactions=frame, settings={}))

    assert result["expenses"] == {"total_amount": 0, "main": [], "transfers_and_cash": []}
    assert result["income"] == {
        "total_amount": 100,
        "main": [{"category": "Остальное", "amount": 100}],
    }


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_events_page_only_expenses_with_few_categories(
    mock_rates: MagicMock,
    mock_stocks: MagicMock,
) -> None:
    """Если категорий меньше семи, блок «Остальное» не добавляется."""
    frame = pd.DataFrame(
        {
            "Дата операции": ["21.12.2021 10:00:00", "21.12.2021 11:00:00"],
            "Статус": ["OK", "OK"],
            "Сумма платежа": [-100.0, -50.0],
            "Категория": ["Аптеки", "Такси"],
        }
    )

    result = json.loads(views.events_page("2021-12-21", transactions=frame, settings={}))

    assert result["expenses"]["main"] == [
        {"category": "Аптеки", "amount": 100},
        {"category": "Такси", "amount": 50},
    ]
    assert result["income"] == {"total_amount": 0, "main": []}


@patch("src.views.get_stock_prices", return_value=[])
@patch("src.views.get_currency_rates", return_value=[])
def test_events_page_exact_seven_categories_without_remainder(
    mock_rates: MagicMock,
    mock_stocks: MagicMock,
) -> None:
    """Ровно семь категорий выводятся без лишнего «Остальное»."""
    rows = [("21.12.2021 10:00:00", "OK", -(100.0 * index), f"Кат{index}") for index in range(1, 8)]
    frame = pd.DataFrame(rows, columns=["Дата операции", "Статус", "Сумма платежа", "Категория"])

    result = json.loads(views.events_page("2021-12-21", transactions=frame, settings={}))

    assert len(result["expenses"]["main"]) == 7
    assert all(item["category"] != "Остальное" for item in result["expenses"]["main"])
