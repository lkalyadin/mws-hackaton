-- Учебная денормализация Northwind для навыка «Нормальные формы».
-- Собирается из demo_northwind; перезапуск пересоздаёт таблицы.

create schema if not exists demo_northwind_wide;

drop table if exists demo_northwind_wide.orders_flat;
drop table if exists demo_northwind_wide.orders_wide;

-- 1НФ: несколько позиций заказа склеены в одну ячейку items.
create table demo_northwind_wide.orders_flat (
    order_id         integer primary key,
    customer_name    text,
    customer_city    text,
    customer_country text,
    employee_name    text,
    order_date       date,
    items            text not null,
    order_total      numeric(12,2)
);

insert into demo_northwind_wide.orders_flat
select o.order_id,
       c.company_name,
       c.city,
       c.country,
       e.first_name || ' ' || e.last_name,
       o.order_date,
       string_agg(p.product_name || ' × ' || od.quantity || ' @ ' || od.unit_price, '; '
                   order by od.product_id),
       round(sum(od.unit_price * od.quantity * (1 - od.discount))::numeric, 2)
from demo_northwind.orders o
join demo_northwind.customers c on c.customer_id = o.customer_id
join demo_northwind.employees e on e.employee_id = o.employee_id
join demo_northwind.order_details od on od.order_id = o.order_id
join demo_northwind.products p on p.product_id = od.product_id
group by o.order_id, c.company_name, c.city, c.country,
         e.first_name, e.last_name, o.order_date;

-- 2НФ/3НФ: атомарно, но атрибуты клиента/товара/категории дублируются в каждой строке.
create table demo_northwind_wide.orders_wide (
    order_id         integer not null,
    line_no          integer not null,
    order_date       date,
    customer_id      text,
    customer_name    text,
    customer_city    text,
    customer_country text,
    employee_name    text,
    shipper_name     text,
    product_id       integer,
    product_name     text,
    category_name    text,
    supplier_name    text,
    unit_price       numeric(12,2),
    quantity         integer,
    discount         real,
    primary key (order_id, line_no)
);

insert into demo_northwind_wide.orders_wide
select od.order_id,
       row_number() over (partition by od.order_id order by od.product_id),
       o.order_date,
       c.customer_id,
       c.company_name,
       c.city,
       c.country,
       e.first_name || ' ' || e.last_name,
       s.company_name,
       p.product_id,
       p.product_name,
       cat.category_name,
       sup.company_name,
       od.unit_price,
       od.quantity,
       od.discount
from demo_northwind.order_details od
join demo_northwind.orders o on o.order_id = od.order_id
join demo_northwind.customers c on c.customer_id = o.customer_id
join demo_northwind.employees e on e.employee_id = o.employee_id
join demo_northwind.shippers s on s.shipper_id = o.ship_via
join demo_northwind.products p on p.product_id = od.product_id
join demo_northwind.categories cat on cat.category_id = p.category_id
join demo_northwind.suppliers sup on sup.supplier_id = p.supplier_id;
