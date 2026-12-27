# Приложение для анализа банковских операций

Курсовая работа Sky.pro по проекту 1. Приложение читает операции из Excel-файла `data/operations.xlsx`, формирует JSON для веб-страниц, ищет операции и считает отчеты по тратам. Валюты и акции для веб-страниц задаются в `user_settings.json`.

## Что реализовано

Веб-страницы (`src/views.py`):

- `main(date)` создает ответ для страницы «Главная»: приветствие по времени суток, карты с суммой расходов и кешбэком, топ-5 транзакций по сумме платежа, курсы валют и цены акций. Данные берутся с начала месяца по указанную дату.
- `events_page(date, period="M")` создает ответ для страницы «События»: расходы с топ-7 категорий и «Остальное», переводы и наличные, поступления по всем категориям, курсы валют и цены акций. Периоды: `W` (неделя), `M` (месяц), `Y` (год), `ALL` (все данные до указанной даты).

Сервисы (`src/services.py`):

- `profitable_categories_cashback(data, year, month)` считает сумму фактического кешбэка по категориям за месяц и сортирует по убыванию.
- `investment_bank(month, transactions, limit)` считает сумму, которую можно было бы отложить в «Инвесткопилку» за счет округления расходов.
- `simple_search(data, query)` ищет операции по описанию и категории без учета регистра.
- `search_phone_numbers(data)` ищет операции с мобильными номерами в описании.
- `search_transfers_to_individuals(data)` ищет переводы физлицам в категории «Переводы».

Отчеты (`src/reports.py`):

- `report_to_file` сохраняет результат отчета в CSV. Поддерживаются вызовы `@report_to_file`, `@report_to_file()` и `@report_to_file("имя_файла.csv")`. По умолчанию файл пишется в `reports/<имя_функции>_report.csv`.
- `spending_by_category(transactions, category, date=None)` возвращает траты по категории по месяцам за последние три месяца.
- `spending_by_weekday(transactions, date=None)` возвращает средние траты по каждому дню недели за последние три месяца.
- `spending_by_workday(transactions, date=None)` возвращает средние траты в рабочий и выходной день за последние три месяца.

Если дата в отчете не передана, берется текущая дата. В расчет попадают успешные расходные операции за период от даты на три месяца назад до указанной даты включительно.

## Запуск

Нужен Python 3.10+ и Poetry.

```powershell
poetry install --with test,lint
poetry run python -m src.main
```

Демонстрация печатает ответы страниц «Главная» и «События» для даты 21.12.2021 12:00:00. Логи пишутся в консоль и в файл `logs/app.log`.

Курсы валют берутся из API ЦБ РФ. Если оно недоступно, используется open.er-api.com, а затем сохраненные значения. Цены акций берутся из Yahoo Finance, при недоступности используются сохраненные значения. Ошибки API логируются и не прерывают работу страниц.

## Проверки

```powershell
poetry run pytest
poetry run pytest --cov=src --cov-report=term-missing
poetry run flake8 src tests
poetry run isort --check-only src tests
poetry run mypy src tests
```

Тесты не обращаются к сети: запросы к API подменяются через mock, а отчеты сохраняются во временную папку.

## Структура

```text
.
├── data
│   └── operations.xlsx
├── src
│   ├── __init__.py
│   ├── main.py
│   ├── reports.py
│   ├── services.py
│   ├── utils.py
│   └── views.py
├── tests
│   ├── __init__.py
│   ├── test_main.py
│   ├── test_reports.py
│   ├── test_services.py
│   ├── test_utils.py
│   └── test_views.py
├── user_settings.json
├── pyproject.toml
└── README.md
```
