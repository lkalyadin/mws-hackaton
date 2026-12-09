-- 002: демонстрационный «продукт» — схема-каталог для эмуляции MCP.
-- Только синтетические данные: учебный недонормализованный заказ.

create schema if not exists mts_demo_catalog;

create table if not exists mts_demo_catalog.orders_flat (
    order_id       integer primary key,
    customer_name  text not null,
    customer_email text not null,
    item1_name     text,
    item1_qty      integer,
    item1_price    numeric(10,2),
    item2_name     text,
    item2_qty      integer,
    item2_price    numeric(10,2),
    item3_name     text,
    item3_qty      integer,
    item3_price    numeric(10,2)
);

create table if not exists mts_demo_catalog.customers (
    customer_id integer primary key,
    name        text not null,
    email       text not null unique
);

insert into mts_demo_catalog.customers (customer_id, name, email)
values
    (1, 'Иванов Пётр', 'petr@example.com'),
    (2, 'Смирнова Анна', 'anna@example.com')
on conflict do nothing;

insert into mts_demo_catalog.orders_flat
    (order_id, customer_name, customer_email,
     item1_name, item1_qty, item1_price,
     item2_name, item2_qty, item2_price,
     item3_name, item3_qty, item3_price)
values
    (101, 'Иванов Пётр', 'petr@example.com',
     'Клавиатура', 1, 3500.00, 'Мышь', 2, 1200.00, null, null, null),
    (102, 'Смирнова Анна', 'anna@example.com',
     'Монитор', 1, 24000.00, 'Кабель HDMI', 1, 800.00, 'Клавиатура', 1, 3600.00),
    (103, 'Иванов Пётр', 'petr@example.com',
     'Клавиатура', 1, 3600.00, null, null, null, null, null, null)
on conflict do nothing;
