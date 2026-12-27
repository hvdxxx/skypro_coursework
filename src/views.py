"""Формирование JSON-ответов для веб-страниц «Главная» и «События»."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import pandas as pd
import requests

from src.utils import (json_dumps, load_transactions, load_user_settings, parse_date, parse_operation_datetime,
                       successful_transactions)

logger = logging.getLogger(__name__)

CURRENCY_API_URL = "https://www.cbr-xml-daily.ru/daily_json.js"
CURRENCY_FALLBACK_URL = "https://open.er-api.com/v6/latest/USD"
STOCK_API_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
STOCK_FALLBACK_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}"
REQUEST_TIMEOUT = 10
REQUEST_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
TRANSFERS_CASH_CATEGORIES = ("Наличные", "Переводы")
FALLBACK_CURRENCY_RATES = {
    "USD": 81.9,
    "EUR": 87.6,
    "CNY": 11.4,
    "GBP": 104.0,
    "RUB": 1.0,
}
FALLBACK_STOCK_PRICES = {
    "AAPL": 345.67,
    "AMZN": 274.21,
    "GOOGL": 292.91,
    "MSFT": 466.63,
    "TSLA": 393.52,
}


def get_greeting(moment: datetime) -> str:
    """Возвращает приветствие в зависимости от времени суток.

    Args:
        moment: Дата и время, для которых определяется приветствие.

    Returns:
        Строка приветствия: «Доброе утро», «Добрый день», «Добрый вечер»
        или «Доброй ночи».
    """
    hour = moment.hour
    if 6 <= hour <= 11:
        return "Доброе утро"
    if 12 <= hour <= 17:
        return "Добрый день"
    if 18 <= hour <= 22:
        return "Добрый вечер"
    return "Доброй ночи"


def _fetch_json(url: str, params: dict[str, str] | None = None) -> Any:
    """Выполняет GET-запрос и возвращает разобранный JSON или None при ошибке."""
    try:
        response = requests.get(url, params=params, headers=REQUEST_HEADERS, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as error:
        logger.error("Ошибка запроса к %s: %s", url, error)
        return None


def _extract_cbr_rates(data: Any) -> dict[str, float]:
    """Извлекает курсы валют к рублю из ответа ЦБ РФ."""
    rates: dict[str, float] = {}
    if not isinstance(data, dict):
        return rates
    valute = data.get("Valute")
    if not isinstance(valute, dict):
        return rates
    for code, info in valute.items():
        if not isinstance(info, dict):
            continue
        try:
            value = float(info["Value"])
            nominal = float(info.get("Nominal", 1))
        except (KeyError, TypeError, ValueError):
            continue
        if nominal > 0 and value > 0:
            rates[str(code).upper()] = value / nominal
    return rates


def _extract_fallback_rates(data: Any) -> dict[str, float]:
    """Извлекает курсы валют к рублю из ответа open.er-api.com (база USD)."""
    rates: dict[str, float] = {}
    if not isinstance(data, dict):
        return rates
    raw_rates = data.get("rates")
    if not isinstance(raw_rates, dict):
        return rates
    try:
        rub_per_usd = float(raw_rates["RUB"])
    except (KeyError, TypeError, ValueError):
        return rates
    if rub_per_usd <= 0:
        return rates
    for code, value in raw_rates.items():
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            continue
        if numeric_value > 0:
            rates[str(code).upper()] = rub_per_usd / numeric_value
    return rates


def get_currency_rates(currencies: list[str]) -> list[dict[str, Any]]:
    """Получает курсы валют к рублю через API ЦБ РФ.

    При недоступности основного API используется резервный сервис
    open.er-api.com, а затем сохраненные резервные значения. Ошибки API не
    приводят к исключению: проблемные валюты пропускаются и логируются.

    Args:
        currencies: Список буквенных кодов валют из настроек пользователя.

    Returns:
        Список словарей вида ``{"currency": "USD", "rate": 81.9}``.
    """
    if not currencies:
        return []

    primary_rates = _extract_cbr_rates(_fetch_json(CURRENCY_API_URL))
    fallback_rates: dict[str, float] | None = None
    result: list[dict[str, Any]] = []

    for raw_code in currencies:
        code = str(raw_code).strip().upper()
        if not code:
            continue
        rate = 1.0 if code == "RUB" else primary_rates.get(code)
        if rate is None and code != "RUB":
            if fallback_rates is None:
                fallback_rates = _extract_fallback_rates(_fetch_json(CURRENCY_FALLBACK_URL))
            rate = fallback_rates.get(code)
        if rate is None or rate <= 0:
            rate = FALLBACK_CURRENCY_RATES.get(code)
            if rate is not None:
                logger.warning("Для валюты %s используется резервный курс", code)
        if rate is None or rate <= 0:
            logger.warning("Не удалось получить курс валюты %s", code)
            continue
        result.append({"currency": code, "rate": round(float(rate), 2)})
    return result


def _extract_yahoo_price(data: Any) -> float | None:
    """Извлекает цену акции из ответа Yahoo Finance Chart API."""
    if not isinstance(data, dict):
        return None
    chart = data.get("chart")
    if not isinstance(chart, dict):
        return None
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return None
    first_result = results[0]

    meta = first_result.get("meta")
    if isinstance(meta, dict) and meta.get("regularMarketPrice") is not None:
        try:
            price = float(meta["regularMarketPrice"])
            if price > 0:
                return price
        except (TypeError, ValueError):
            pass

    indicators = first_result.get("indicators")
    if isinstance(indicators, dict):
        quotes = indicators.get("quote")
        if isinstance(quotes, list) and quotes and isinstance(quotes[0], dict):
            closes = quotes[0].get("close")
            if isinstance(closes, list):
                for close in reversed(closes):
                    if close is None:
                        continue
                    try:
                        close_price = float(close)
                    except (TypeError, ValueError):
                        continue
                    if close_price > 0:
                        return close_price
    return None


def get_stock_prices(stocks: list[str]) -> list[dict[str, Any]]:
    """Получает стоимости акций через Yahoo Finance Chart API.

    При недоступности основного адреса используется резервный адрес Yahoo
    и сохраненные резервные значения. Ошибки по отдельным тикерам
    логируются, остальные акции продолжают обрабатываться.

    Args:
        stocks: Список тикеров акций из настроек пользователя.

    Returns:
        Список словарей вида ``{"stock": "AAPL", "price": 150.12}``.
    """
    result: list[dict[str, Any]] = []
    params = {"range": "1d", "interval": "1d"}
    for raw_symbol in stocks:
        symbol = str(raw_symbol).strip()
        if not symbol:
            continue
        encoded_symbol = quote(symbol, safe="")
        price = _extract_yahoo_price(_fetch_json(STOCK_API_URL.format(symbol=encoded_symbol), params=params))
        if price is None or price <= 0:
            price = _extract_yahoo_price(_fetch_json(STOCK_FALLBACK_URL.format(symbol=encoded_symbol), params=params))
        if price is None or price <= 0:
            price = FALLBACK_STOCK_PRICES.get(symbol.upper())
            if price is not None:
                logger.warning("Для акции %s используется резервная цена", symbol)
        if price is None or price <= 0:
            logger.warning("Не удалось получить цену акции %s", symbol)
            continue
        result.append({"stock": symbol, "price": round(float(price), 2)})
    return result


def _safe_text(value: Any) -> str:
    """Возвращает строку для JSON, заменяя пустые и NaN-значения на пустую строку."""
    if value is None:
        return ""
    try:
        if bool(pd.isna(value)):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value)


def _filter_period(transactions: pd.DataFrame, start: datetime | None, end: datetime) -> pd.DataFrame:
    """Фильтрует успешные операции за период и добавляет колонку с датой."""
    filtered = successful_transactions(transactions)
    if "Дата операции" not in filtered.columns:
        empty = filtered.iloc[0:0].copy()
        empty["_operation_date"] = pd.NaT
        return empty
    operation_dates = parse_operation_datetime(filtered["Дата операции"])
    mask = operation_dates.notna() & (operation_dates <= end)
    if start is not None:
        mask &= operation_dates >= start
    result = filtered.loc[mask].copy()
    result["_operation_date"] = operation_dates.loc[mask]
    return result


def _filled_categories(rows: pd.DataFrame) -> pd.Series:
    """Возвращает категории операций, заменяя пропуски на «Остальное»."""
    if "Категория" not in rows.columns:
        return pd.Series("Остальное", index=rows.index, dtype="object")
    categories = rows["Категория"]
    return categories.where(categories.notna(), "Остальное").astype(str)


def main(
    date: str,
    transactions: pd.DataFrame | None = None,
    settings: dict[str, list[str]] | None = None,
) -> str:
    """Формирует JSON-ответ для страницы «Главная».

    Args:
        date: Дата и время в формате ``YYYY-MM-DD HH:MM:SS``.
        transactions: Таблица операций. Если не передана, загружается из
            файла ``data/operations.xlsx``.
        settings: Пользовательские настройки валют и акций. Если не переданы,
            загружаются из ``user_settings.json``.

    Returns:
        JSON-строка с приветствием, данными по картам, топ-5 транзакциями,
        курсами валют и ценами акций.
    """
    moment = parse_date(date)
    data = load_transactions() if transactions is None else transactions
    user_settings = load_user_settings() if settings is None else settings

    start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = moment.replace(hour=23, minute=59, second=59, microsecond=999999)
    period = _filter_period(data, start, end)

    cards: list[dict[str, Any]] = []
    if not period.empty and {"Номер карты", "Сумма платежа"} <= set(period.columns):
        amount_series = pd.to_numeric(period["Сумма платежа"], errors="coerce")
        card_rows = period.loc[period["Номер карты"].notna()].copy()
        if not card_rows.empty:
            card_amounts = amount_series.loc[card_rows.index]
            card_rows["_expense"] = card_amounts.where(card_amounts < 0, 0.0).abs()
            grouped_cards = card_rows.groupby("Номер карты")["_expense"].sum()
            sorted_cards = sorted(grouped_cards.items(), key=lambda item: float(item[1]), reverse=True)
            for card_number, total_spent in sorted_cards:
                digits = "".join(character for character in str(card_number) if character.isdigit())[-4:]
                if not digits:
                    continue
                spent = round(float(total_spent), 2)
                cards.append(
                    {
                        "last_digits": digits,
                        "total_spent": spent,
                        "cashback": round(spent / 100, 2),
                    }
                )

    top_transactions: list[dict[str, Any]] = []
    if not period.empty and "Сумма платежа" in period.columns:
        candidates = period.copy()
        candidates["_amount"] = pd.to_numeric(candidates["Сумма платежа"], errors="coerce")
        candidates = candidates.dropna(subset=["_amount"]).sort_values("_amount", ascending=False, kind="stable")
        for _, row in candidates.head(5).iterrows():
            operation_date = row["_operation_date"]
            top_transactions.append(
                {
                    "date": operation_date.strftime("%d.%m.%Y") if pd.notna(operation_date) else "",
                    "amount": round(float(row["_amount"]), 2),
                    "category": _safe_text(row.get("Категория")),
                    "description": _safe_text(row.get("Описание")),
                }
            )

    response = {
        "greeting": get_greeting(moment),
        "cards": cards,
        "top_transactions": top_transactions,
        "currency_rates": get_currency_rates(user_settings.get("user_currencies", [])),
        "stock_prices": get_stock_prices(user_settings.get("user_stocks", [])),
    }
    return json_dumps(response)


def _period_start(moment: datetime, period: str) -> datetime | None:
    """Вычисляет начало диапазона для страницы «События»."""
    code = period.strip().upper()
    if code in {"W", "WW"}:
        return (moment - timedelta(days=moment.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    if code in {"M", "MM"}:
        return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if code in {"Y", "YY"}:
        return moment.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    if code in {"ALL", "ALLALL"}:
        return None
    raise ValueError(f"Неподдерживаемый период: {period!r}")


def events_page(
    date: str,
    period: str = "M",
    transactions: pd.DataFrame | None = None,
    settings: dict[str, list[str]] | None = None,
) -> str:
    """Формирует JSON-ответ для страницы «События».

    Args:
        date: Дата (или дата и время) в формате ``YYYY-MM-DD``.
        period: Диапазон данных: ``W`` — неделя, ``M`` — месяц, ``Y`` — год,
            ``ALL`` — все данные до указанной даты.
        transactions: Таблица операций. Если не передана, загружается из
            файла ``data/operations.xlsx``.
        settings: Пользовательские настройки валют и акций.

    Returns:
        JSON-строка с расходами, поступлениями, курсами валют и ценами акций.

    Raises:
        ValueError: Если передан неподдерживаемый период.
    """
    moment = parse_date(date)
    data = load_transactions() if transactions is None else transactions
    user_settings = load_user_settings() if settings is None else settings

    start = _period_start(moment, period)
    end = moment.replace(hour=23, minute=59, second=59, microsecond=999999)
    period_rows = _filter_period(data, start, end)

    expenses_section: dict[str, Any] = {"total_amount": 0, "main": [], "transfers_and_cash": []}
    income_section: dict[str, Any] = {"total_amount": 0, "main": []}

    if not period_rows.empty and "Сумма платежа" in period_rows.columns:
        amounts = pd.to_numeric(period_rows["Сумма платежа"], errors="coerce")

        expense_rows = period_rows.loc[amounts < 0].copy()
        if not expense_rows.empty:
            expense_rows["_amount"] = amounts.loc[expense_rows.index].abs()
            expense_categories = _filled_categories(expense_rows)
            grouped_expenses = (
                expense_rows.groupby(expense_categories)["_amount"]
                .sum()
                .sort_values(ascending=False, kind="stable")
            )
            total_expenses = int(round(float(expense_rows["_amount"].sum())))

            transfers_and_cash = [
                {"category": str(category), "amount": int(round(float(value)))}
                for category, value in grouped_expenses.items()
                if category in TRANSFERS_CASH_CATEGORIES
            ]

            named_expenses = grouped_expenses.drop(
                labels=[category for category in TRANSFERS_CASH_CATEGORIES if category in grouped_expenses.index],
                errors="ignore",
            )
            remainder = 0.0
            if "Остальное" in named_expenses.index:
                remainder = float(named_expenses.loc["Остальное"])
                named_expenses = named_expenses.drop(labels=["Остальное"], errors="ignore")

            main_expenses = [
                {"category": str(category), "amount": int(round(float(value)))}
                for category, value in named_expenses.head(7).items()
            ]
            remainder += float(named_expenses.iloc[7:].sum())
            if remainder > 0:
                main_expenses.append({"category": "Остальное", "amount": int(round(remainder))})

            expenses_section = {
                "total_amount": total_expenses,
                "main": main_expenses,
                "transfers_and_cash": transfers_and_cash,
            }

        income_rows = period_rows.loc[amounts > 0].copy()
        if not income_rows.empty:
            income_rows["_amount"] = amounts.loc[income_rows.index]
            income_categories = _filled_categories(income_rows)
            grouped_income = (
                income_rows.groupby(income_categories)["_amount"]
                .sum()
                .sort_values(ascending=False, kind="stable")
            )
            income_section = {
                "total_amount": int(round(float(income_rows["_amount"].sum()))),
                "main": [
                    {"category": str(category), "amount": int(round(float(value)))}
                    for category, value in grouped_income.items()
                ],
            }

    response = {
        "expenses": expenses_section,
        "income": income_section,
        "currency_rates": get_currency_rates(user_settings.get("user_currencies", [])),
        "stock_prices": get_stock_prices(user_settings.get("user_stocks", [])),
    }
    return json_dumps(response)
