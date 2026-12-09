# Northwind (PostgreSQL) — учебный датасет

Классическая демонстрационная БД Microsoft Northwind, версия для PostgreSQL.

- Источник: https://github.com/pthom/northwind_psql (commit `cd0ef28d66369fbe177778e604e4be0f153c9e5c`)
- Оригинал: Microsoft Northwind (http://northwinddatabase.codeplex.com/license)
- Лицензия: Microsoft Public License (Ms-PL) — текст в `LICENSE-MS-PL.txt`
- Файл: `northwind.sql`, ~350 КБ, 14 таблиц, данные — `INSERT`-ами

## Что внутри

`customers`, `orders`, `order_details` (составной PK `order_id, product_id`),
`products`, `categories`, `suppliers`, `shippers`, `employees` (self-FK `reports_to`),
`territories`, `region`, `employee_territories` (составной PK), `us_states`,
`customer_demographics`, `customer_customer_demo`.

## Загрузка на сервер

```bash
cd ~/projects/mts-chat-bot
.venv/bin/python scripts/load_northwind.py
```

Скрипт создаёт схему `demo_northwind` в `appdb` и прогоняет `northwind.sql` с
`search_path=demo_northwind` (без `CREATE DATABASE`). Повторный запуск пересоздаёт
таблицы заново (`DROP TABLE IF EXISTS` в скрипте) — данные не дублируются.

Проверка:

```bash
psql -h 127.0.0.1 -p 5430 -U appuser -d appdb -c "\dt demo_northwind.*"
psql -h 127.0.0.1 -p 5430 -U appuser -d appdb -c "select count(*) from demo_northwind.orders;"
```
