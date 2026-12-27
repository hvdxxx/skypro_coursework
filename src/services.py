"""Сервисы для анализа банковских операций."""

from __future__ import annotations

import logging
import math
import operator
import re
from datetime import datetime
from functools import reduce
from typing import Any

import pandas as pd

from src.utils import json_dumps, records_from_dataframe, to_dataframe

logger = logging.getLogger(__name__)

MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+7|8|7)[\s\-]*\(?9\d{2}\)?[\s\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
)
PERSON_TRANSFER_PATTERN = re.compile(r"[А-ЯЁA-Z][а-яёa-z]+\s+[А-ЯЁA-Z]\.", re.IGNORECASE)
RECORD_DATE_FORMATS = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d")


def _parse_record_datetime(value: Any) -> datetime | None:
    """Разбирает дату из словаря транзакции в поддерживаемых форматах."""
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, datetime):
        return value
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "nat", "none"}:
        return None
    for date_format in RECORD_DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _as_float(value: Any) -> float | None:
    """Преобразует значение в float, возвращая None для пустых и нечисловых значений."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number):
        return None
    return number


def _is_failed_record(record: dict[str, Any]) -> bool:
    """Проверяет, имеет ли транзакция статус FAILED."""
    status = record.get("Статус")
    return status is not None and str(status).strip().upper() == "FAILED"


def _in_month(record: dict[str, Any], year: int, month: int) -> bool:
    """Проверяет, относится ли успешная транзакция к указанному месяцу и году."""
    if _is_failed_record(record):
        return False
    operation_date = _parse_record_datetime(record.get("Дата операции"))
    return operation_date is not None and operation_date.year == year and operation_date.month == month


def _accumulate_cashback(totals: dict[str, float], record: dict[str, Any]) -> dict[str, float]:
    """Накапливает фактический кешбэк по категориям для одной транзакции."""
    cashback = _as_float(record.get("Кэшбэк"))
    if cashback is None or cashback <= 0:
        return totals
    raw_category = record.get("Категория")
    category = "Остальное" if raw_category is None or str(raw_category).strip() == "" else str(raw_category)
    totals[category] = totals.get(category, 0.0) + cashback
    return totals


def profitable_categories_cashback(
    data: pd.DataFrame | list[dict[str, Any]],
    year: int,
    month: int,
) -> str:
    """Анализирует выгодность категорий повышенного кешбэка за месяц.

    Для каждой категории суммируется фактический кешбэк из поля «Кэшбэк»
    по успешным операциям за указанный месяц. Чем больше сумма кешбэка,
    тем выгоднее категория. Результат отсортирован по убыванию.

    Args:
        data: Таблица или список словарей с транзакциями.
        year: Год анализа.
        month: Месяц анализа (число от 1 до 12).

    Returns:
        JSON-объект вида ``{"Категория": сумма_кешбэка}``.

    Raises:
        ValueError: Если номер месяца вне диапазона от 1 до 12.
    """
    target_year = int(year)
    target_month = int(month)
    if not 1 <= target_month <= 12:
        raise ValueError(f"Месяц должен быть в диапазоне 1..12: {month!r}")
    records = records_from_dataframe(to_dataframe(data))
    relevant_records = filter(lambda record: _in_month(record, target_year, target_month), records)
    totals: dict[str, float] = reduce(_accumulate_cashback, relevant_records, {})
    cashback = {
        category: int(total) if float(total).is_integer() else round(total, 2)
        for category, total in totals.items()
    }
    sorted_cashback = dict(sorted(cashback.items(), key=lambda item: item[1], reverse=True))
    logger.info("Рассчитан кешбэк по %d категориям за %04d-%02d", len(sorted_cashback), target_year, target_month)
    return json_dumps(sorted_cashback)


def _rounding_extra(record: dict[str, Any], month_key: str, limit: int) -> float:
    """Возвращает сумму округления одной расходной операции до шага limit."""
    if _is_failed_record(record):
        return 0.0
    operation_date = _parse_record_datetime(record.get("Дата операции"))
    if operation_date is None or operation_date.strftime("%Y-%m") != month_key:
        return 0.0
    amount = _as_float(record.get("Сумма операции"))
    if amount is None or amount >= 0:
        return 0.0
    absolute_amount = abs(amount)
    remainder = absolute_amount % limit
    if math.isclose(remainder, 0.0, abs_tol=1e-9) or math.isclose(remainder, float(limit), abs_tol=1e-9):
        return 0.0
    return float(limit) - remainder


def investment_bank(month: str, transactions: list[dict[str, Any]], limit: int) -> float:
    """Рассчитывает сумму пополнения «Инвесткопилки» за месяц.

    Каждая расходная операция округляется вверх до кратного ``limit``;
    разница между округленной и фактической суммой попадает в копилку.

    Args:
        month: Месяц в формате ``YYYY-MM``.
        transactions: Список словарей с полями «Дата операции» и «Сумма операции».
        limit: Шаг округления (положительное целое число).

    Returns:
        Сумма, которую удалось бы отложить в «Инвесткопилку».

    Raises:
        ValueError: Если месяц имеет неверный формат или шаг округления
            не является положительным целым числом.
    """
    if not isinstance(month, str) or not MONTH_PATTERN.match(month.strip()):
        raise ValueError(f"Месяц должен быть в формате YYYY-MM: {month!r}")
    month_key = month.strip()
    try:
        datetime.strptime(month_key, "%Y-%m")
    except ValueError as error:
        raise ValueError(f"Некорректный месяц: {month!r}") from error
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        raise ValueError("Предел округления должен быть положительным целым числом")

    total = reduce(
        operator.add,
        map(lambda record: _rounding_extra(record, month_key, limit), transactions),
        0.0,
    )
    logger.info("Инвесткопилка за %s: %.2f", month_key, total)
    return round(float(total), 2)


def _text_value(value: Any) -> str:
    """Возвращает строковое значение поля транзакции."""
    return "" if value is None else str(value)


def simple_search(data: pd.DataFrame | list[dict[str, Any]], query: str) -> str:
    """Ищет транзакции по подстроке в описании или категории.

    Поиск нечувствителен к регистру.

    Args:
        data: Таблица или список словарей с транзакциями.
        query: Строка поиска.

    Returns:
        JSON-массив найденных транзакций.
    """
    records = records_from_dataframe(to_dataframe(data))
    needle = str(query).casefold()

    def matches(record: dict[str, Any]) -> bool:
        description = _text_value(record.get("Описание")).casefold()
        category = _text_value(record.get("Категория")).casefold()
        return needle in description or needle in category

    result = list(filter(matches, records))
    logger.info("Простой поиск по запросу %r нашел %d транзакций", query, len(result))
    return json_dumps(result)


def search_phone_numbers(data: pd.DataFrame | list[dict[str, Any]]) -> str:
    """Ищет транзакции, в описании которых есть валидный мобильный номер.

    Поддерживаются форматы с префиксом +7, 8 или 7, с пробелами, дефисами
    и скобками, например ``+7 (900) 000-00-00`` и ``89000000000``.

    Args:
        data: Таблица или список словарей с транзакциями.

    Returns:
        JSON-массив найденных транзакций.
    """
    records = records_from_dataframe(to_dataframe(data))

    def matches(record: dict[str, Any]) -> bool:
        return PHONE_PATTERN.search(_text_value(record.get("Описание"))) is not None

    result = list(filter(matches, records))
    logger.info("Поиск по телефонным номерам нашел %d транзакций", len(result))
    return json_dumps(result)


def search_transfers_to_individuals(data: pd.DataFrame | list[dict[str, Any]]) -> str:
    """Ищет переводы физическим лицам.

    Подходящей считается транзакция из категории «Переводы», в описании
    которой есть имя и первая буква фамилии с точкой, например «Валерий А.».

    Args:
        data: Таблица или список словарей с транзакциями.

    Returns:
        JSON-массив найденных транзакций.
    """
    records = records_from_dataframe(to_dataframe(data))

    def matches(record: dict[str, Any]) -> bool:
        category = _text_value(record.get("Категория")).strip().casefold()
        description = _text_value(record.get("Описание"))
        return category == "переводы" and PERSON_TRANSFER_PATTERN.search(description) is not None

    result = list(filter(matches, records))
    logger.info("Поиск переводов физическим лицам нашел %d транзакций", len(result))
    return json_dumps(result)
