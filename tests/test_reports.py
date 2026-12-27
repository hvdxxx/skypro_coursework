import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from src import reports


@pytest.fixture(autouse=True)
def isolated_report_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Изолирует папку отчетов по умолчанию во временной директории."""
    report_dir = tmp_path / "reports"
    monkeypatch.setattr(reports, "DEFAULT_REPORT_DIR", report_dir)
    return report_dir


def test_decorator_without_parentheses_saves_default_file(isolated_report_dir: Path) -> None:
    """Декоратор без параметра сохраняет DataFrame в файл по умолчанию."""

    @reports.report_to_file
    def sample_report() -> pd.DataFrame:
        return pd.DataFrame({"Категория": ["Аптеки"], "Сумма": [100]})

    result = sample_report()
    report_file = isolated_report_dir / "sample_report_report.csv"

    assert result.equals(pd.DataFrame({"Категория": ["Аптеки"], "Сумма": [100]}))
    assert report_file.exists()
    content = report_file.read_text(encoding="utf-8-sig")
    assert "Категория,Сумма" in content
    assert "Аптеки,100" in content
    assert sample_report.__name__ == "sample_report"


def test_decorator_with_empty_parentheses_saves_default_file(isolated_report_dir: Path) -> None:
    """Декоратор со скобками без имени файла тоже использует имя по умолчанию."""

    @reports.report_to_file()
    def text_report() -> str:
        return "готово"

    assert text_report() == "готово"
    assert (isolated_report_dir / "text_report_report.csv").read_text(encoding="utf-8") == "готово"


def test_decorator_with_filename_saves_to_custom_path(tmp_path: Path) -> None:
    """Декоратор с параметром сохраняет отчет по заданному пути."""
    target = tmp_path / "nested" / "custom_report.csv"

    @reports.report_to_file(str(target))
    def custom_report() -> pd.DataFrame:
        return pd.DataFrame({"День недели": ["понедельник"], "Средние траты": [10.5]})

    result = custom_report()

    assert len(result) == 1
    assert target.exists()
    assert "понедельник,10.5" in target.read_text(encoding="utf-8-sig")


def test_decorator_rejects_invalid_filename_type() -> None:
    """Нестрока и не функция в качестве параметра декоратора запрещены."""
    decorator: Any = reports.report_to_file
    with pytest.raises(TypeError, match="Имя файла"):
        decorator(123)


def test_save_report_logs_file_path(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    """Сохранение отчета пишет информационное сообщение в лог."""
    target = tmp_path / "report.csv"
    with caplog.at_level(logging.INFO, logger="src.reports"):
        reports._save_report("данные", target)

    assert target.read_text(encoding="utf-8") == "данные"
    assert "Отчет сохранен" in caplog.text


def test_resolve_end_date_uses_current_date() -> None:
    """Если дата не передана, берется текущая дата без времени."""
    with patch("src.reports.datetime") as mock_datetime:
        mock_datetime.now.return_value = datetime(2024, 4, 15, 13, 45, 30)
        result = reports._resolve_end_date(None)

    assert result == pd.Timestamp("2024-04-15")


def test_resolve_end_date_accepts_strings_and_datetime() -> None:
    """Строковые даты и datetime приводятся к началу дня."""
    assert reports._resolve_end_date("2024-04-15 13:45:00") == pd.Timestamp("2024-04-15")
    assert reports._resolve_end_date("15.04.2024") == pd.Timestamp("2024-04-15")
    assert reports._resolve_end_date(datetime(2024, 4, 15, 13, 45)) == pd.Timestamp("2024-04-15")


def test_period_bounds_three_months() -> None:
    """Период отчета начинается на три месяца раньше конечной даты."""
    start, end = reports._period_bounds("2024-04-15")

    assert start == pd.Timestamp("2024-01-15")
    assert end == pd.Timestamp("2024-04-15")


def test_prepare_expenses_empty() -> None:
    """Пустая таблица возвращает пустой набор расходов и границы периода."""
    expenses, start, end = reports._prepare_expenses(pd.DataFrame(), "2024-04-15")

    assert expenses.empty
    assert list(expenses.columns) == ["_date", "_amount"]
    assert start == pd.Timestamp("2024-01-15")
    assert end == pd.Timestamp("2024-04-15")


def test_prepare_expenses_missing_columns() -> None:
    """Без обязательных колонок выбрасывается ValueError."""
    frame = pd.DataFrame({"Дата операции": ["15.04.2024 10:00:00"]})
    with pytest.raises(ValueError, match="обязательные колонки"):
        reports._prepare_expenses(frame, "2024-04-15")


def test_prepare_expenses_filters_failed_dates_and_income() -> None:
    """Остаются только расходные успешные операции внутри периода."""
    frame = pd.DataFrame(
        {
            "Дата операции": [
                "14.01.2024 23:59:59",
                "15.01.2024 00:00:00",
                "20.02.2024 12:00:00",
                "15.04.2024 23:59:59",
                "16.04.2024 00:00:00",
                "21.02.2024 12:00:00",
                "22.02.2024 12:00:00",
                "23.02.2024 12:00:00",
                "не дата",
            ],
            "Статус": ["OK", "OK", "FAILED", "OK", "OK", "OK", "OK", "OK", "OK"],
            "Сумма платежа": [-1.0, -100.0, -200.0, -300.0, -400.0, 500.0, None, "abc", -900.0],
        }
    )

    expenses, start, end = reports._prepare_expenses(frame, "2024-04-15")

    assert start == pd.Timestamp("2024-01-15")
    assert end == pd.Timestamp("2024-04-15")
    assert list(expenses["_date"]) == [
        pd.Timestamp("2024-01-15 00:00:00"),
        pd.Timestamp("2024-04-15 23:59:59"),
    ]
    assert list(expenses["_amount"]) == [100.0, 300.0]


def test_daily_expenses_fills_missing_days_with_zero() -> None:
    """В ежедневном ряду дни без трат заполняются нулями."""
    expenses = pd.DataFrame(
        {
            "_date": [pd.Timestamp("2024-01-02 12:00:00")],
            "_amount": [500.0],
        }
    )

    result = reports._daily_expenses(expenses, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-03"))

    assert list(result["Дата"]) == [
        pd.Timestamp("2024-01-01"),
        pd.Timestamp("2024-01-02"),
        pd.Timestamp("2024-01-03"),
    ]
    assert list(result["Сумма трат"]) == [0.0, 500.0, 0.0]


def make_category_transactions() -> pd.DataFrame:
    rows = [
        ("14.01.2024 23:59:59", "OK", -999.0, "Супермаркеты"),
        ("15.01.2024 00:00:00", "OK", -100.0, "Супермаркеты"),
        ("20.01.2024 12:00:00", "OK", -50.5, "супермаркеты"),
        ("10.02.2024 12:00:00", "OK", -200.0, "Супермаркеты"),
        ("15.04.2024 23:59:59", "OK", -300.0, "Супермаркеты"),
        ("16.04.2024 00:00:00", "OK", -999.0, "Супермаркеты"),
        ("10.02.2024 13:00:00", "OK", -500.0, "Аптеки"),
        ("11.02.2024 13:00:00", "OK", 1000.0, "Супермаркеты"),
        ("12.02.2024 13:00:00", "FAILED", -400.0, "Супермаркеты"),
        ("13.02.2024 13:00:00", "OK", -20.0, None),
    ]
    return pd.DataFrame(rows, columns=["Дата операции", "Статус", "Сумма платежа", "Категория"])


def test_spending_by_category_groups_by_month(isolated_report_dir: Path) -> None:
    """Отчет по категории суммирует траты по месяцам и пишет CSV."""
    result = reports.spending_by_category(make_category_transactions(), "  СУПЕРМАРКЕТЫ ", "2024-04-15")

    expected = pd.DataFrame(
        {
            "Месяц": ["2024-01", "2024-02", "2024-04"],
            "Категория": ["СУПЕРМАРКЕТЫ"] * 3,
            "Сумма трат": [150.5, 200.0, 300.0],
        }
    )
    assert result.equals(expected)
    assert (isolated_report_dir / "spending_by_category_report.csv").exists()


def test_spending_by_category_no_matches() -> None:
    """Если подходящих трат нет, возвращается пустой отчет с колонками."""
    result = reports.spending_by_category(make_category_transactions(), "Нет категории", "2024-04-15")

    assert result.empty
    assert list(result.columns) == ["Месяц", "Категория", "Сумма трат"]


def test_spending_by_category_empty_dataframe() -> None:
    """Для пустого DataFrame возвращается пустой отчет."""
    result = reports.spending_by_category(pd.DataFrame(), "Супермаркеты", "2024-04-15")

    assert result.empty
    assert list(result.columns) == ["Месяц", "Категория", "Сумма трат"]


def test_spending_by_category_missing_category_column() -> None:
    """Без колонки категории отчет не строится."""
    frame = pd.DataFrame(
        {
            "Дата операции": ["15.01.2024 10:00:00"],
            "Сумма платежа": [-100.0],
        }
    )
    with pytest.raises(ValueError, match="Категория"):
        reports.spending_by_category(frame, "Супермаркеты", "2024-04-15")


def make_weekday_transactions() -> pd.DataFrame:
    rows = [
        ("31.12.2023 12:00:00", "OK", -999.0),
        ("01.01.2024 10:00:00", "OK", -1000.0),
        ("01.01.2024 11:00:00", "OK", -500.0),
        ("02.01.2024 10:00:00", "OK", -500.0),
        ("02.01.2024 11:00:00", "OK", -300.0),
        ("06.01.2024 10:00:00", "OK", -700.0),
        ("07.01.2024 10:00:00", "OK", -300.0),
        ("08.01.2024 10:00:00", "FAILED", -5000.0),
        ("09.01.2024 10:00:00", "OK", 1000.0),
        ("01.04.2024 10:00:00", "OK", -2000.0),
        ("02.04.2024 10:00:00", "OK", -999.0),
    ]
    return pd.DataFrame(rows, columns=["Дата операции", "Статус", "Сумма платежа"])


def test_spending_by_weekday_average_daily_spending(isolated_report_dir: Path) -> None:
    """Отчет по дням недели содержит семь строк со средними тратами за день."""
    result = reports.spending_by_weekday(make_weekday_transactions(), "2024-04-01")

    assert list(result.columns) == ["День недели", "Средние траты"]
    assert list(result["День недели"]) == list(reports.WEEKDAYS)
    assert list(result["Средние траты"]) == [250.0, 61.54, 0.0, 0.0, 0.0, 53.85, 23.08]
    assert (isolated_report_dir / "spending_by_weekday_report.csv").exists()


def test_spending_by_weekday_default_date_and_empty_data() -> None:
    """Без даты берется текущая дата; пустые данные дают семь нулевых строк."""
    with patch("src.reports.datetime") as mock_datetime:
        mock_datetime.now.return_value = datetime(2024, 4, 1, 12, 0, 0)
        result = reports.spending_by_weekday(pd.DataFrame())

    assert len(result) == 7
    assert list(result["Средние траты"]) == [0.0] * 7


def test_spending_by_weekday_missing_columns() -> None:
    """Отчет по дням недели требует дату и сумму платежа."""
    with pytest.raises(ValueError, match="обязательные колонки"):
        reports.spending_by_weekday(pd.DataFrame({"Категория": ["Аптеки"]}), "2024-04-01")


def test_spending_by_workday_average_spending(isolated_report_dir: Path) -> None:
    """Отчет по типу дня содержит две строки: рабочий и выходной."""
    result = reports.spending_by_workday(make_weekday_transactions(), "2024-04-01")

    expected = pd.DataFrame({"Тип дня": ["рабочий", "выходной"], "Средние траты": [65.15, 38.46]})
    assert result.equals(expected)
    assert (isolated_report_dir / "spending_by_workday_report.csv").exists()


def test_spending_by_workday_empty_data() -> None:
    """Для пустых данных возвращаются две строки с нулями."""
    result = reports.spending_by_workday(pd.DataFrame(), "2024-04-01")

    assert list(result["Тип дня"]) == ["рабочий", "выходной"]
    assert list(result["Средние траты"]) == [0.0, 0.0]
