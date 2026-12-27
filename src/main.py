"""Точка входа для демонстрации работы приложения."""

from __future__ import annotations

import logging
from pathlib import Path

from src.views import events_page, main

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DEMO_DATE = "2021-12-21 12:00:00"


def configure_logging(level: int = logging.INFO) -> None:
    """Настраивает вывод логов в консоль и файл ``logs/app.log``."""
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_dir / "app.log", encoding="utf-8"),
        ],
        force=True,
    )


def run_demo(date: str = DEFAULT_DEMO_DATE) -> None:
    """Выводит JSON-ответы страниц «Главная» и «События» для указанной даты.

    Args:
        date: Дата и время в формате ``YYYY-MM-DD HH:MM:SS``.
    """
    configure_logging()
    logger = logging.getLogger(__name__)
    logger.info("Запуск демонстрации для даты %s", date)
    print("Страница «Главная»:")
    print(main(date))
    print("Страница «События»:")
    print(events_page(date, "M"))


if __name__ == "__main__":
    run_demo()
