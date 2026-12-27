import json
from datetime import datetime
from typing import Any, cast

import pandas as pd
import pytest

from src import services


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2024, 1, 15, 10, 0), datetime(2024, 1, 15, 10, 0)),
        (pd.Timestamp("2024-01-15 10:00:00"), datetime(2024, 1, 15, 10, 0)),
        ("15.01.2024 10:20:30", datetime(2024, 1, 15, 10, 20, 30)),
        ("15.01.2024", datetime(2024, 1, 15)),
        ("2024-01-15 10:20:30", datetime(2024, 1, 15, 10, 20, 30)),
        ("2024-01-15", datetime(2024, 1, 15)),
        ("2024-01-15T10:20:30Z", datetime(2024, 1, 15, 10, 20, 30)),
        ("2024-01-15T10:20:30+03:00", datetime(2024, 1, 15, 10, 20, 30)),
    ],
)
def test_parse_record_datetime_supported(value: Any, expected: datetime) -> None:
    """Даты транзакций разбираются из поддерживаемых форматов."""
    assert services._parse_record_datetime(value) == expected


@pytest.mark.parametrize("value", [None, "", "nan", "NaT", "none", "не дата", "2024-99-99"])
def test_parse_record_datetime_invalid(value: Any) -> None:
    """Пустые и некорректные значения превращаются в None."""
    assert services._parse_record_datetime(value) is None


def test_as_float() -> None:
    """Числовые и строковые значения преобразуются в float."""
    assert services._as_float(None) is None
    assert services._as_float("12.5") == 12.5
    assert services._as_float(5) == 5.0
    assert services._as_float("abc") is None
    assert services._as_float(float("nan")) is None


def test_is_failed_record() -> None:
    """Статус FAILED определяется без учета регистра и пробелов."""
    assert services._is_failed_record({}) is False
    assert services._is_failed_record({"Статус": None}) is False
    assert services._is_failed_record({"Статус": "ok"}) is False
    assert services._is_failed_record({"Статус": " failed "}) is True


def test_in_month() -> None:
    """Проверка месяца учитывает статус, год и месяц операции."""
    record = {"Дата операции": "15.01.2024", "Статус": "OK"}
    assert services._in_month(record, 2024, 1) is True
    assert services._in_month(record, 2023, 1) is False
    assert services._in_month(record, 2024, 2) is False
    assert services._in_month({"Дата операции": "15.01.2024", "Статус": "FAILED"}, 2024, 1) is False
    assert services._in_month({"Дата операции": "не дата", "Статус": "OK"}, 2024, 1) is False


def test_accumulate_cashback() -> None:
    """Фактический кешбэк суммируется по категориям, пустые значения игнорируются."""
    totals: dict[str, float] = {}
    assert services._accumulate_cashback(totals, {"Кэшбэк": None}) == {}
    assert services._accumulate_cashback(totals, {"Кэшбэк": "abc"}) == {}
    assert services._accumulate_cashback(totals, {"Кэшбэк": -5}) == {}
    assert services._accumulate_cashback(totals, {"Кэшбэк": 10, "Категория": "Аптеки"}) == {"Аптеки": 10.0}
    assert services._accumulate_cashback(totals, {"Кэшбэк": "5.5", "Категория": "Аптеки"}) == {"Аптеки": 15.5}
    assert services._accumulate_cashback(totals, {"Кэшбэк": 5.5, "Категория": None}) == {
        "Аптеки": 15.5,
        "Остальное": 5.5,
    }
    assert services._accumulate_cashback(totals, {"Кэшбэк": 2, "Категория": "  "}) == {
        "Аптеки": 15.5,
        "Остальное": 7.5,
    }


def make_cashback_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("15.01.2024 10:00:00", "OK", 10.5, "Аптеки"),
            ("20.01.2024 10:00:00", "OK", 100, "Супермаркеты"),
            ("21.01.2024 10:00:00", "OK", 20.5, "Аптеки"),
            ("22.01.2024 10:00:00", "FAILED", 1000, "Аптеки"),
            ("15.02.2024 10:00:00", "OK", 50, "Такси"),
            ("15.01.2023 10:00:00", "OK", 50, "Такси"),
            ("16.01.2024 10:00:00", "OK", None, "Транспорт"),
            ("17.01.2024 10:00:00", "OK", 3, None),
            ("18.01.2024 10:00:00", "OK", 2, "  "),
            ("19.01.2024 10:00:00", "OK", 5.25, "Одежда"),
            ("19.01.2024 11:00:00", "OK", -10, "Возврат"),
        ],
        columns=["Дата операции", "Статус", "Кэшбэк", "Категория"],
    )


def test_profitable_categories_cashback_json() -> None:
    """Выгодные категории сортируются по убыванию фактического кешбэка."""
    result = json.loads(services.profitable_categories_cashback(make_cashback_frame(), 2024, 1))

    assert result == {"Супермаркеты": 100, "Аптеки": 31, "Одежда": 5.25, "Остальное": 5}
    assert list(result) == ["Супермаркеты", "Аптеки", "Одежда", "Остальное"]


def test_profitable_categories_cashback_accepts_records() -> None:
    """Сервис принимает как DataFrame, так и список словарей."""
    records = cast(list[dict[str, Any]], make_cashback_frame().to_dict("records"))
    result = json.loads(services.profitable_categories_cashback(records, 2024, 1))

    assert result["Аптеки"] == 31


def test_profitable_categories_cashback_empty() -> None:
    """Для пустых данных возвращается пустой JSON-объект."""
    assert json.loads(services.profitable_categories_cashback([], 2024, 1)) == {}


@pytest.mark.parametrize("month", [0, 13, -1])
def test_profitable_categories_cashback_invalid_month(month: int) -> None:
    """Некорректный номер месяца вызывает ValueError."""
    with pytest.raises(ValueError, match="Месяц должен быть в диапазоне"):
        services.profitable_categories_cashback([], 2024, month)


def test_investment_bank_calculates_rounding() -> None:
    """Инвесткопилка суммирует округления только по расходным операциям месяца."""
    transactions: list[dict[str, Any]] = [
        {"Дата операции": "2024-01-15", "Сумма операции": -1712},
        {"Дата операции": "15.01.2024 10:00:00", "Сумма операции": -1700},
        {"Дата операции": "2024-01-16T10:00:00", "Сумма операции": 500},
        {"Дата операции": "2024-01-16", "Сумма операции": "bad"},
        {"Дата операции": "2024-01-16"},
        {"Дата операции": "2024-02-01", "Сумма операции": -100},
        {"Дата операции": "bad", "Сумма операции": -100},
        {"Дата операции": None, "Сумма операции": -100},
        {"Дата операции": "2024-01-17", "Сумма операции": -100, "Статус": "FAILED"},
        {"Дата операции": "2024-01-18", "Сумма операции": -10.5},
        {"Дата операции": "2024-01-19", "Сумма операции": -100.25},
    ]

    assert services.investment_bank("2024-01", transactions, 50) == 127.25
    assert services.investment_bank("2024-01", [{"Дата операции": "2024-01-15", "Сумма операции": -1712}], 10) == 8.0
    assert services.investment_bank("2024-01", [], 50) == 0.0


@pytest.mark.parametrize("month", [202401, "2024-1", "2024-13", "2024-00", "2024-01-01", ""])
def test_investment_bank_invalid_month(month: Any) -> None:
    """Неверный формат месяца вызывает ValueError."""
    with pytest.raises(ValueError, match="[Мм]есяц"):
        services.investment_bank(month, [], 50)


@pytest.mark.parametrize("limit", [0, -50, "50", 50.0, True])
def test_investment_bank_invalid_limit(limit: Any) -> None:
    """Шаг округления должен быть положительным целым числом."""
    with pytest.raises(ValueError, match="Предел округления"):
        services.investment_bank("2024-01", [], limit)


def test_text_value() -> None:
    """None превращается в пустую строку, остальные значения в строку."""
    assert services._text_value(None) == ""
    assert services._text_value(123) == "123"


def make_search_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Описание": ["Лента Супермаркет", "Аптека Вита", None, "Ozon.ru"],
            "Категория": ["Супермаркеты", "Аптеки", "Супермаркеты", None],
            "Сумма платежа": [-100.0, -50.0, -20.0, -10.0],
        }
    )


def test_simple_search_case_insensitive_description_and_category() -> None:
    """Простой поиск ищет подстроку в описании и категории без учета регистра."""
    frame = make_search_frame()

    by_description = json.loads(services.simple_search(frame, "лЕнТа"))
    assert [item["Описание"] for item in by_description] == ["Лента Супермаркет"]

    by_category = json.loads(services.simple_search(frame, "СУПЕР"))
    assert len(by_category) == 2
    assert {item["Категория"] for item in by_category} == {"Супермаркеты"}

    records = cast(list[dict[str, Any]], frame.to_dict("records"))
    by_ozon = json.loads(services.simple_search(records, "ozon"))
    assert [item["Описание"] for item in by_ozon] == ["Ozon.ru"]

    nothing = json.loads(services.simple_search(frame, "нет такого"))
    assert nothing == []


def test_simple_search_empty_query_returns_all() -> None:
    """Пустая строка поиска подходит ко всем описаниям."""
    result = json.loads(services.simple_search(make_search_frame(), ""))
    assert len(result) == 4


def test_search_phone_numbers_valid_and_invalid() -> None:
    """Поиск телефонов находит валидные мобильные номера в разных форматах."""
    descriptions = [
        "Тинькофф Мобайл +7 995 555-55-55",
        "МТС Mobile +7 981 333-44-55",
        "8 (900) 123-45-67",
        "89001234567",
        "7-900-123-45-67",
        "Тел: +7(900)000-00-00.",
        "Я МТС +7 921 11-22-33",
        "Городской +7 495 123-45-67",
        "нет телефона",
        "99990001234567",
        "890012345678",
        None,
    ]
    frame = pd.DataFrame({"Описание": descriptions, "Категория": ["Связь"] * len(descriptions)})

    result = json.loads(services.search_phone_numbers(frame))

    found = [item["Описание"] for item in result]
    assert len(found) == 6
    assert "Тинькофф Мобайл +7 995 555-55-55" in found
    assert "8 (900) 123-45-67" in found
    assert "89001234567" in found
    assert "Я МТС +7 921 11-22-33" not in found
    assert "Городской +7 495 123-45-67" not in found
    assert "890012345678" not in found


def test_search_transfers_to_individuals() -> None:
    """Поиск переводов физлицам проверяет категорию и шаблон имени."""
    frame = pd.DataFrame(
        {
            "Категория": [
                "Переводы",
                "Переводы",
                "Переводы",
                "Переводы",
                "Переводы",
                "Переводы",
                "Другое",
                "переводы",
                "Переводы",
                None,
            ],
            "Описание": [
                "Валерий А.",
                "Сергей З.",
                "Артем П.",
                "Перевод Кредитная карта. ТП 10.2 RUR",
                'На р/с ООО "ФОРТУНА"',
                "Иван С. перевод",
                "Петр И.",
                "анна к.",
                "Иван С",
                "Петр И.",
            ],
            "Сумма платежа": [-100.0] * 10,
        }
    )

    result = json.loads(services.search_transfers_to_individuals(frame))

    assert [item["Описание"] for item in result] == [
        "Валерий А.",
        "Сергей З.",
        "Артем П.",
        "Иван С. перевод",
        "анна к.",
    ]


def test_search_transfers_to_individuals_accepts_records() -> None:
    """Поиск переводов принимает список словарей."""
    records = [{"Категория": "Переводы", "Описание": "Валерий А."}]

    result = json.loads(services.search_transfers_to_individuals(records))

    assert len(result) == 1
