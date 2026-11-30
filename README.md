# FOUNDEX API: тестирование FastAPI

API каталога стартапов FOUNDEX на FastAPI и тесты к нему: позитивные, негативные и проверка обработки ошибок.

## API

Документация: `http://127.0.0.1:8000/docs` (Swagger).

| Метод | Адрес | Что делает |
|---|---|---|
| GET | `/startups` | **LIST**: каталог с фильтрами `category`, `stage`, `min_amount`, `max_amount`, `search` и страницами `limit`, `offset` |
| GET | `/startups/{id}` | **DETAIL**: один стартап, 404 если не найден |
| POST | `/startups` | создать (201), 409 если название занято, 422 при неверных данных |
| PUT / DELETE | `/startups/{id}` | изменить / удалить |
| GET | `/startups/{id}/funding?currency=KGS` | сумма в другой валюте через внешний сервис курсов: 502 если сервис упал, 504 если не ответил |

Любая непойманная ошибка возвращает 500 с коротким сообщением, без трассировки.

## Тесты

`tests/test_api.py`: 42 теста, 15 позитивных и 27 негативных (маркеры `positive` и `negative`).
Внешний сервис курсов в тестах подменяется, интернет не нужен.

## Отчёты (создаются автоматически при запуске pytest)

- `reports/report.html` — библиотека **pytest-html**, с колонками «Тип» и «Что проверяется»;
- `reports/test_report.docx` — библиотека **python-docx**: итог, сводка по разделам, таблица по каждому тесту, текст ошибок.

`reports/*_bug_demo.*` — прогон, где обработка 404 и 502/504 специально убрана: 4 теста упали, отчёты это показывают.

## Запуск

```
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest                             # тесты + оба отчёта в reports/
uvicorn app.main:app --reload      # сервер, документация на /docs
```
