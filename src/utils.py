"""Вспомогательные функции для загрузки и подготовки данных."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_PATH = BASE_DIR / "data" / "operations.xlsx"
DEFAULT_SETTINGS_PATH = BASE_DIR / "user_settings.json"

DEFAULT_SETTINGS: dict[str, list[str]] = {
    "user_currencies": ["USD", "EUR"],
    "user_stocks": ["AAPL", "AMZN", "GOOGL", "MSFT", "TSLA"],
}

DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y")


def load_transactions(file_path: str | Path = DEFAULT_DATA_PATH) -> pd.DataFrame:
    """Загружает транзакции из Excel-файла.

    Args:
        file_path: Путь к Excel-файлу с операциями.

    Returns:
        DataFrame с операциями. Если файл не найден, пуст или его не удалось
        прочитать, возвращается пустой DataFrame.
    """
    path = Path(file_path)
    try:
        transactions = pd.read_excel(path)
    except FileNotFoundError:
        logger.error("Файл с транзакциями не найден: %s", path)
        return pd.DataFrame()
    except Exception as error:  # noqa: BLE001 - защищаемся от ошибок чтения Excel
        logger.error("Не удалось прочитать файл %s: %s", path, error)
        return pd.DataFrame()

    if transactions.empty:
        logger.warning("Файл с транзакциями пуст: %s", path)
        return pd.DataFrame()

    logger.info("Загружено транзакций: %d из файла %s", len(transactions), path)
    return transactions


def load_user_settings(file_path: str | Path = DEFAULT_SETTINGS_PATH) -> dict[str, list[str]]:
    """Загружает пользовательские настройки валют и акций.

    Args:
        file_path: Путь к JSON-файлу настроек.

    Returns:
        Словарь с ключами ``user_currencies`` и ``user_stocks``. При ошибке
        чтения или некорректном содержимом используются значения по умолчанию.
    """
    settings: dict[str, list[str]] = {key: list(value) for key, value in DEFAULT_SETTINGS.items()}
    path = Path(file_path)

    try:
        with open(path, encoding="utf-8") as file:
            raw_settings = json.load(file)
    except (OSError, ValueError) as error:
        logger.warning("Не удалось загрузить настройки из %s: %s", path, error)
        return settings

    if not isinstance(raw_settings, dict):
        logger.warning("Файл настроек %s должен содержать JSON-объект", path)
        return settings

    for key in ("user_currencies", "user_stocks"):
        value = raw_settings.get(key)
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            settings[key] = [item.strip() for item in value if item.strip()]
        else:
            logger.warning("Некорректное значение настройки %s, используются значения по умолчанию", key)

    return settings


def parse_date(value: str | datetime) -> datetime:
    """Преобразует строку с датой в datetime.

    Поддерживаются форматы ``YYYY-MM-DD HH:MM:SS``, ``YYYY-MM-DD``,
    ``DD.MM.YYYY HH:MM:SS`` и ``DD.MM.YYYY``.

    Args:
        value: Дата в виде строки или готовый datetime.

    Returns:
        Объект datetime.

    Raises:
        ValueError: Если строку не удалось разобрать ни в одном формате.
    """
    if isinstance(value, datetime):
        return value
    text = value.strip()
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format)
        except ValueError:
            continue
    raise ValueError(f"Некорректная дата: {value!r}")


def parse_operation_datetime(values: pd.Series) -> pd.Series:
    """Преобразует колонку дат операций к типу datetime.

    Основной формат значений в Excel — ``DD.MM.YYYY HH:MM:SS``. Для
    тестовых и пользовательских данных дополнительно поддерживаются
    ISO-форматы.

    Args:
        values: Серия со строками дат.

    Returns:
        Серия с датами; нераспознанные значения становятся NaT.
    """
    parsed: pd.Series = pd.to_datetime(values, format="%d.%m.%Y %H:%M:%S", errors="coerce")
    missing_mask = parsed.isna() & values.notna()
    if bool(missing_mask.any()):
        parsed = parsed.copy()
        parsed.loc[missing_mask] = pd.to_datetime(
            values[missing_mask],
            format="mixed",
            dayfirst=True,
            errors="coerce",
        )
    return parsed


def to_dataframe(data: pd.DataFrame | list[dict[str, Any]]) -> pd.DataFrame:
    """Приводит данные транзакций к DataFrame.

    Args:
        data: DataFrame или список словарей с транзакциями.

    Returns:
        Копия DataFrame с транзакциями.
    """
    if isinstance(data, pd.DataFrame):
        return data.copy()
    return pd.DataFrame(data)


def successful_transactions(transactions: pd.DataFrame) -> pd.DataFrame:
    """Исключает операции со статусом FAILED.

    Args:
        transactions: Таблица транзакций.

    Returns:
        Копия таблицы без неуспешных операций.
    """
    if "Статус" not in transactions.columns:
        return transactions.copy()
    statuses = transactions["Статус"].astype(str).str.upper()
    return transactions.loc[statuses != "FAILED"].copy()


def _clean_cell(value: Any) -> Any:
    """Заменяет NaN/NaT на None и приводит скалярные значения к типам Python."""
    if value is None:
        return None
    if isinstance(value, (list, dict, tuple)):
        return value
    try:
        if bool(pd.isna(value)):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, pd.Timestamp):
        return value.strftime("%d.%m.%Y %H:%M:%S")
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M:%S")
    if hasattr(value, "item"):
        try:
            return value.item()
        except (ValueError, AttributeError):
            return value
    return value


def records_from_dataframe(transactions: pd.DataFrame) -> list[dict[str, Any]]:
    """Преобразует DataFrame в список словарей, пригодный для JSON.

    Args:
        transactions: Таблица транзакций.

    Returns:
        Список словарей, где отсутствующие значения заменены на None.
    """
    records: list[dict[str, Any]] = []
    for row in transactions.to_dict(orient="records"):
        records.append({str(key): _clean_cell(value) for key, value in row.items()})
    return records


def json_dumps(data: Any) -> str:
    """Сериализует данные в JSON с поддержкой кириллицы.

    Args:
        data: Данные для сериализации.

    Returns:
        Строка JSON с отступами.
    """
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)
