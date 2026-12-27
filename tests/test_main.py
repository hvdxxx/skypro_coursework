import logging
import runpy
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src import main as main_module


def close_root_handlers() -> None:
    """Закрывает обработчики корневого логера после теста."""
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        handler.close()
        root_logger.removeHandler(handler)


def test_configure_logging_creates_log_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Настройка логирования создает папку logs и файл app.log."""
    monkeypatch.setattr(main_module, "BASE_DIR", tmp_path)
    try:
        main_module.configure_logging(logging.INFO)
        logging.getLogger("src.test").info("проверка лога")
        log_file = tmp_path / "logs" / "app.log"
        for handler in logging.getLogger().handlers:
            handler.flush()
        assert log_file.exists()
        assert "проверка лога" in log_file.read_text(encoding="utf-8")
    finally:
        close_root_handlers()


def test_run_demo_prints_pages(capsys: pytest.CaptureFixture[str]) -> None:
    """Демонстрация печатает ответы главной страницы и страницы событий."""
    with (
        patch.object(main_module, "configure_logging") as mock_configure,
        patch.object(main_module, "main", return_value='{"page": "main"}') as mock_main,
        patch.object(main_module, "events_page", return_value='{"page": "events"}') as mock_events,
    ):
        main_module.run_demo()
        mock_configure.assert_called_once_with()
        mock_main.assert_called_once_with(main_module.DEFAULT_DEMO_DATE)
        mock_events.assert_called_once_with(main_module.DEFAULT_DEMO_DATE, "M")

    captured = capsys.readouterr().out
    assert "Страница «Главная»:" in captured
    assert '{"page": "main"}' in captured
    assert "Страница «События»:" in captured
    assert '{"page": "events"}' in captured


def test_run_demo_with_custom_date(capsys: pytest.CaptureFixture[str]) -> None:
    """Демонстрация принимает собственную дату."""
    with (
        patch.object(main_module, "configure_logging"),
        patch.object(main_module, "main", return_value="{}") as mock_main,
        patch.object(main_module, "events_page", return_value="{}") as mock_events,
    ):
        main_module.run_demo("2024-01-01 10:00:00")
        mock_main.assert_called_once_with("2024-01-01 10:00:00")
        mock_events.assert_called_once_with("2024-01-01 10:00:00", "M")
    assert "Страница «Главная»:" in capsys.readouterr().out


def test_main_module_can_be_run_as_script(capsys: pytest.CaptureFixture[str]) -> None:
    """Блок if __name__ == "__main__" запускает демонстрацию."""
    mock_main: MagicMock = MagicMock(return_value='{"ok": "main"}')
    mock_events: MagicMock = MagicMock(return_value='{"ok": "events"}')
    with patch("src.views.main", mock_main), patch("src.views.events_page", mock_events):
        runpy.run_path(str(Path(main_module.__file__)), run_name="__main__")
    output = capsys.readouterr().out
    assert '{"ok": "main"}' in output
    assert '{"ok": "events"}' in output
    mock_main.assert_called_once()
    mock_events.assert_called_once()
    close_root_handlers()
