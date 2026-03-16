# SQL Tables to Excel

Скрипт проходит по папке с SQL-файлами и создает Excel-файл с тремя столбцами:

- `database_name` - имя папки, где лежит SQL-файл (считается именем базы).
- `sql_file_name` - имя SQL-файла.
- `tables` - имя таблицы из запроса, найденной после `FROM`/`JOIN`.

Формат данных: длинная таблица, где одна строка = одна таблица в SQL.

Особенности:

- CTE (из `WITH ... AS (...)`) исключаются.
- Имена таблиц сохраняются со схемой (`public.TableName`).
- Используются `pathlib` и `polars`.
- Стиль Excel-таблицы: `Table Style Medium 15`.
- Колонки автоматически подгоняются по ширине содержимого.
- SQL-файлы, начинающиеся на `tpl_`, пропускаются.

## Запуск

```bash
.venv/Scripts/python main.py ../equal_portfolio_producer/data/input/sql -o output/sql_tables.xlsx
```

Пример входной папки:

`../equal_portfolio_producer/data/input/sql`
