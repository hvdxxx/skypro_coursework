import json
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src import utils


def test_load_transactions_success(tmp_path: Path) -> None:
    """Читает непустой Excel-файл с транзакциями."""
    file_path = tmp_path / "operations.xlsx"
    pd.DataFrame([{"Категория": "Супермаркеты", "Сумма платежа": -100.0}]).to_excel(file_path, index=False)

    result = utils.load_transactions(file_path)

    assert len(result) == 1
    assert result.loc[0, "Категория"] == "Супермаркеты"


def test_load_transactions_empty_file(tmp_path: Path) -> None:
    """Для пустого Excel-файла возвращается пустой DataFrame."""
    file_path = tmp_path / "empty.xlsx"
    pd.DataFrame().to_excel(file_path, index=False)

    assert utils.load_transactions(file_path).empty


def test_load_transactions_missing_file(tmp_path: Path) -> None:
    """Для отсутствующего файла возвращается пустой DataFrame."""
    assert utils.load_transactions(tmp_path / "missing.xlsx").empty


@patch("src.utils.pd.read_excel", side_effect=PermissionError("нет доступа"))
def test_load_transactions_read_error(mock_read: Any, tmp_path: Path) -> None:
    """Ошибка чтения Excel не приводит к исключению."""
    result = utils.load_transactions(tmp_path / "operations.xlsx")

    assert result.empty
    mock_read.assert_called_once()


def test_load_user_settings_success(tmp_path: Path) -> None:
    """Загружает валюты и акции из корректного JSON."""
    settings_path = tmp_path / "user_settings.json"
    settings_path.write_text(
        json.dumps({"user_currencies": [" USD ", "", "EUR"], "user_stocks": ["AAPL", "MSFT"]}),
        encoding="utf-8",
    )

    result = utils.load_user_settings(settings_path)

    assert result == {"user_currencies": ["USD", "EUR"], "user_stocks": ["AAPL", "MSFT"]}


def test_load_user_settings_missing_file(tmp_path: Path) -> None:
    """При отсутствии файла используются настройки по умолчанию."""
    result = utils.load_user_settings(tmp_path / "missing.json")

    assert result == utils.DEFAULT_SETTINGS
    assert result is not utils.DEFAULT_SETTINGS


def test_load_user_settings_invalid_json(tmp_path: Path) -> None:
    """При некорректном JSON используются настройки по умолчанию."""
    settings_path = tmp_path / "broken.json"
    settings_path.write_text("{не json", encoding="utf-8")

    result = utils.load_user_settings(settings_path)

    assert result == utils.DEFAULT_SETTINGS


def test_load_user_settings_not_a_dict(tmp_path: Path) -> None:
    """JSON-массив вместо объекта не принимается."""
    settings_path = tmp_path / "list.json"
    settings_path.write_text('["USD", "EUR"]', encoding="utf-8")

    result = utils.load_user_settings(settings_path)

    assert result == utils.DEFAULT_SETTINGS


def test_load_user_settings_invalid_values(tmp_path: Path) -> None:
    """Некорректные значения отдельных настроек заменяются значениями по умолчанию."""
    settings_path = tmp_path / "invalid_values.json"
    settings_path.write_text(
        json.dumps({"user_currencies": "USD", "user_stocks": ["AAPL", 123]}),
        encoding="utf-8",
    )

    result = utils.load_user_settings(settings_path)

    assert result == utils.DEFAULT_SETTINGS


def test_load_user_settings_partial_dict(tmp_path: Path) -> None:
    """Если задан только один ключ, второй остается по умолчанию."""
    settings_path = tmp_path / "partial.json"
    settings_path.write_text(json.dumps({"user_currencies": ["EUR"]}), encoding="utf-8")

    result = utils.load_user_settings(settings_path)

    assert result == {"user_currencies": ["EUR"], "user_stocks": utils.DEFAULT_SETTINGS["user_stocks"]}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2024-05-20 12:30:00", datetime(2024, 5, 20, 12, 30)),
        ("2024-05-20", datetime(2024, 5, 20)),
        ("20.05.2024 12:30:00", datetime(2024, 5, 20, 12, 30)),
        ("20.05.2024", datetime(2024, 5, 20)),
    ],
)
def test_parse_date_formats(value: str, expected: datetime) -> None:
    """Поддерживаются ISO- и российский форматы даты и времени."""
    assert utils.parse_date(value) == expected


def test_parse_date_returns_datetime_as_is() -> None:
    """Готовый datetime возвращается без изменений."""
    moment = datetime(2024, 1, 2, 3, 4, 5)
    assert utils.parse_date(moment) is moment


def test_parse_date_invalid() -> None:
    """Некорректная строка даты вызывает ValueError."""
    with pytest.raises(ValueError, match="Некорректная дата"):
        utils.parse_date("20/05/2024")


def test_parse_operation_datetime_primary_format() -> None:
    """Основной формат Excel разбирается без смешанного парсинга."""
    values = pd.Series(["01.02.2024 10:15:00", "02.02.2024 11:00:00", None])
    result = utils.parse_operation_datetime(values)

    assert result.loc[0] == pd.Timestamp("2024-02-01 10:15:00")
    assert result.loc[1] == pd.Timestamp("2024-02-02 11:00:00")
    assert pd.isna(result.loc[2])


def test_parse_operation_datetime_mixed_formats() -> None:
    """При наличии других форматов выполняется смешанный разбор с dayfirst."""
    values = pd.Series(["2024-02-03 12:00:00", "03.02.2024 13:00:00", "битая дата"])
    result = utils.parse_operation_datetime(values)

    assert result.loc[0] == pd.Timestamp("2024-02-03 12:00:00")
    assert result.loc[1] == pd.Timestamp("2024-02-03 13:00:00")
    assert pd.isna(result.loc[2])


def test_to_dataframe_list_creates_dataframe() -> None:
    """Список словарей преобразуется в DataFrame."""
    result = utils.to_dataframe([{"a": 1}, {"a": 2}])
    assert list(result["a"]) == [1, 2]


def test_to_dataframe_returns_copy() -> None:
    """Для DataFrame возвращается копия, а не исходный объект."""
    original = pd.DataFrame({"a": [1, 2]})
    result = utils.to_dataframe(original)

    assert result.equals(original)
    assert result is not original


def test_successful_transactions_filters_failed() -> None:
    """Операции FAILED исключаются из таблицы."""
    frame = pd.DataFrame({"Статус": ["OK", "FAILED", "failed", "OK"], "Сумма": [1, 2, 3, 4]})
    result = utils.successful_transactions(frame)

    assert list(result["Сумма"]) == [1, 4]
    assert result is not frame


def test_successful_transactions_without_status_column() -> None:
    """Без колонки статуса возвращается копия исходной таблицы."""
    frame = pd.DataFrame({"Сумма": [1, 2]})
    result = utils.successful_transactions(frame)

    assert result.equals(frame)
    assert result is not frame


def test_clean_cell_handles_various_values() -> None:
    """Служебные значения преобразуются в JSON-совместимые."""
    now = datetime(2024, 5, 20, 10, 30)
    assert utils._clean_cell(None) is None
    assert utils._clean_cell([1, 2]) == [1, 2]
    assert utils._clean_cell({"a": 1}) == {"a": 1}
    assert utils._clean_cell((1, 2)) == (1, 2)
    assert utils._clean_cell(float("nan")) is None
    assert utils._clean_cell(pd.NA) is None
    assert utils._clean_cell(pd.Timestamp(now)) == "20.05.2024 10:30:00"
    assert utils._clean_cell(now) == "20.05.2024 10:30:00"
    assert utils._clean_cell(np.int64(5)) == 5
    assert utils._clean_cell("строка") == "строка"


def test_clean_cell_handles_failed_item_and_unclear_scalar() -> None:
    """Нестандартные объекты не ломают очистку ячейки."""

    class ItemRaises:
        def item(self) -> int:
            raise ValueError("нельзя")

    item_object = ItemRaises()
    assert utils._clean_cell(item_object) is item_object
    series = pd.Series([1, 2])
    assert utils._clean_cell(series) is series


def test_records_from_dataframe_cleans_values() -> None:
    """DataFrame преобразуется в список словарей без NaN."""
    frame = pd.DataFrame(
        [
            {
                "Дата операции": pd.Timestamp("2024-05-20 12:00:00"),
                "Категория": "Супермаркеты",
                "Описание": None,
                "Сумма": np.float64(10.5),
            }
        ]
    )

    result = utils.records_from_dataframe(frame)

    assert result == [
        {
            "Дата операции": "20.05.2024 12:00:00",
            "Категория": "Супермаркеты",
            "Описание": None,
            "Сумма": 10.5,
        }
    ]


def test_json_dumps_keeps_cyrillic_and_serializes_dates() -> None:
    """JSON содержит кириллицу без экранирования и умеет сериализовать datetime."""
    result = utils.json_dumps({"text": "Привет", "moment": datetime(2024, 5, 20, 10, 30)})
    parsed = json.loads(result)

    assert parsed == {"text": "Привет", "moment": "2024-05-20 10:30:00"}
    assert "Привет" in result
