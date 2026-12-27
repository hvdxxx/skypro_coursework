"""Excel-отчеты по банковским операциям."""

from __future__ import annotations

import logging
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar, overload

import pandas as pd

from src.utils import parse_date, parse_operation_datetime, successful_transactions

logger = logging.getLogger(__name__)

WEEKDAYS = (
    "понедельник",
    "вторник",
    "среда",
    "четверг",
    "пятница",
    "суббота",
    "воскресенье",
)
WORKDAY_TYPES = ("рабочий", "выходной")
DEFAULT_REPORT_DIR = Path("reports")

F = TypeVar("F", bound=Callable[..., Any])


def _save_report(result: Any, path: Path) -> None:
    """Сохраняет результат отчета в CSV-файл."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(result, pd.DataFrame):
        result.to_csv(path, index=False, encoding="utf-8-sig")
    else:
        path.write_text(str(result), encoding="utf-8")
    logger.info("Отчет сохранен в файл %s", path)


@overload
def report_to_file(filename: F) -> F:
    ...


@overload
def report_to_file(filename: Optional[str] = None) -> Callable[[F], F]:
    ...


def report_to_file(filename: Any = None) -> Any:
    """Декоратор, сохраняющий результат функции-отчета в файл.

    Поддерживает три варианта использования:

    * ``@report_to_file`` — файл с именем по умолчанию в папке ``reports``;
    * ``@report_to_file()`` — то же самое;
    * ``@report_to_file("my_report.csv")`` — файл с заданным именем.

    Args:
        filename: Имя файла или декорируемая функция (при использовании без
            скобок).

    Returns:
        Декорированную функцию либо декоратор.

    Raises:
        TypeError: Если передан параметр неподдерживаемого типа.
    """

    def make_wrapper(func: Any, explicit_filename: Optional[str]) -> Any:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = func(*args, **kwargs)
            if explicit_filename:
                target = Path(explicit_filename)
            else:
                target = DEFAULT_REPORT_DIR / f"{func.__name__}_report.csv"
            _save_report(result, target)
            return result

        return wrapper

    if callable(filename):
        return make_wrapper(filename, None)
    if filename is not None and not isinstance(filename, str):
        raise TypeError("Имя файла отчета должно быть строкой")

    def decorator(func: Any) -> Any:
        return make_wrapper(func, filename)

    return decorator


def _resolve_end_date(date: Optional[str | datetime]) -> pd.Timestamp:
    """Определяет конечную дату периода отчета."""
    if date is None:
        return pd.Timestamp(datetime.now()).normalize()
    return pd.Timestamp(parse_date(date)).normalize()


def _period_bounds(date: Optional[str | datetime]) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Возвращает начало и конец периода: три месяца до указанной даты включительно."""
    end_date = _resolve_end_date(date)
    start_date = end_date - pd.DateOffset(months=3)
    return pd.Timestamp(start_date).normalize(), end_date


def _prepare_expenses(
    transactions: pd.DataFrame,
    date: Optional[str | datetime],
) -> tuple[pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    """Готовит расходные операции за последние три месяца.

    Возвращает таблицу с колонками ``_date`` и ``_amount`` (положительная
    сумма расхода), а также границы периода.
    """
    start_date, end_date = _period_bounds(date)
    if transactions.empty:
        empty = pd.DataFrame({"_date": pd.Series(dtype="datetime64[ns]"), "_amount": pd.Series(dtype="float64")})
        return empty, start_date, end_date

    required_columns = {"Дата операции", "Сумма платежа"}
    missing_columns = required_columns - set(transactions.columns)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(f"В таблице транзакций отсутствуют обязательные колонки: {missing}")

    prepared = successful_transactions(transactions)
    operation_dates = parse_operation_datetime(prepared["Дата операции"])
    amounts = pd.to_numeric(prepared["Сумма платежа"], errors="coerce")
    end_exclusive = end_date + pd.DateOffset(days=1)
    mask = (
        operation_dates.notna()
        & (operation_dates >= start_date)
        & (operation_dates < end_exclusive)
        & amounts.notna()
        & (amounts < 0)
    )
    expenses = prepared.loc[mask].copy()
    expenses["_date"] = operation_dates.loc[mask]
    expenses["_amount"] = amounts.loc[mask].abs()
    return expenses, start_date, end_date


def _daily_expenses(expenses: pd.DataFrame, start_date: pd.Timestamp, end_date: pd.Timestamp) -> pd.DataFrame:
    """Возвращает сумму расходов по каждому календарному дню периода."""
    all_days = pd.date_range(start=start_date, end=end_date, freq="D")
    if expenses.empty:
        daily_sums = pd.Series(0.0, index=all_days, dtype="float64")
    else:
        daily = expenses.groupby(expenses["_date"].dt.normalize())["_amount"].sum()
        daily_sums = daily.reindex(all_days, fill_value=0.0)
    return pd.DataFrame({"Дата": all_days, "Сумма трат": daily_sums.to_numpy()})


@report_to_file
def spending_by_category(
    transactions: pd.DataFrame,
    category: str,
    date: Optional[str] = None,
) -> pd.DataFrame:
    """Формирует отчет о тратах по категории за последние три месяца.

    Args:
        transactions: DataFrame с транзакциями.
        category: Название категории расходов.
        date: Конечная дата периода в формате ``YYYY-MM-DD`` или
            ``DD.MM.YYYY``. Если не передана, берется текущая дата.

    Returns:
        DataFrame с колонками ``Месяц``, ``Категория`` и ``Сумма трат``:
        помесячная сумма расходов по указанной категории.

    Raises:
        ValueError: Если в таблице нет обязательных колонок.
    """
    expenses, _, _ = _prepare_expenses(transactions, date)
    if "Категория" not in expenses.columns:
        if transactions.empty:
            return pd.DataFrame(columns=["Месяц", "Категория", "Сумма трат"])
        raise ValueError("В таблице транзакций отсутствует колонка «Категория»")

    target_category = category.strip().casefold()
    categories = expenses["Категория"].fillna("").astype(str).str.strip().str.casefold()
    filtered = expenses.loc[categories == target_category].copy()
    if filtered.empty:
        return pd.DataFrame(columns=["Месяц", "Категория", "Сумма трат"])

    filtered["Месяц"] = filtered["_date"].dt.strftime("%Y-%m")
    filtered["Категория"] = category.strip()
    grouped = filtered.groupby(["Месяц", "Категория"], as_index=False)["_amount"].sum()
    grouped["Сумма трат"] = grouped["_amount"].round(2)
    result = pd.DataFrame(grouped[["Месяц", "Категория", "Сумма трат"]])
    result = result.sort_values("Месяц").reset_index(drop=True)
    logger.info("Отчет по категории %r содержит %d строк", category, len(result))
    return result


@report_to_file
def spending_by_weekday(
    transactions: pd.DataFrame,
    date: Optional[str] = None,
) -> pd.DataFrame:
    """Формирует отчет о средних тратах по дням недели за три месяца.

    Args:
        transactions: DataFrame с транзакциями.
        date: Конечная дата периода в формате ``YYYY-MM-DD`` или
            ``DD.MM.YYYY``. Если не передана, берется текущая дата.

    Returns:
        DataFrame из семи строк с колонками ``День недели`` и
        ``Средние траты``.

    Raises:
        ValueError: Если в таблице нет обязательных колонок.
    """
    expenses, start_date, end_date = _prepare_expenses(transactions, date)
    daily = _daily_expenses(expenses, start_date, end_date)
    daily["День недели"] = [WEEKDAYS[day.weekday()] for day in daily["Дата"]]
    averages = daily.groupby("День недели", sort=False)["Сумма трат"].mean()
    result = averages.reindex(WEEKDAYS).fillna(0.0).reset_index()
    result.columns = ["День недели", "Средние траты"]
    result["Средние траты"] = result["Средние траты"].round(2)
    logger.info("Отчет по дням недели содержит %d строк", len(result))
    return result


@report_to_file
def spending_by_workday(
    transactions: pd.DataFrame,
    date: Optional[str] = None,
) -> pd.DataFrame:
    """Формирует отчет о средних тратах в рабочий и выходной день.

    Args:
        transactions: DataFrame с транзакциями.
        date: Конечная дата периода в формате ``YYYY-MM-DD`` или
            ``DD.MM.YYYY``. Если не передана, берется текущая дата.

    Returns:
        DataFrame из двух строк с колонками ``Тип дня`` и ``Средние траты``.

    Raises:
        ValueError: Если в таблице нет обязательных колонок.
    """
    expenses, start_date, end_date = _prepare_expenses(transactions, date)
    daily = _daily_expenses(expenses, start_date, end_date)
    daily["Тип дня"] = ["рабочий" if day.weekday() < 5 else "выходной" for day in daily["Дата"]]
    averages = daily.groupby("Тип дня", sort=False)["Сумма трат"].mean()
    result = averages.reindex(WORKDAY_TYPES).fillna(0.0).reset_index()
    result.columns = ["Тип дня", "Средние траты"]
    result["Средние траты"] = result["Средние траты"].round(2)
    logger.info("Отчет по рабочим и выходным дням содержит %d строк", len(result))
    return result
