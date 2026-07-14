-- =====================================================================
-- УЧЕБНЫЙ ПРОЕКТ: DATA QUALITY
-- DDL: создание исходных ("грязных" по схеме и данным) таблиц
-- =====================================================================
-- ВНИМАНИЕ: некоторые типы данных в этой схеме намеренно НЕ соответствуют
-- логическому содержанию столбца. Это часть учебного задания.
-- Студентам нужно будет это найти и исправить (включая ALTER TABLE).
-- =====================================================================

DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS products CASCADE;
DROP TABLE IF EXISTS promotions CASCADE;
DROP TABLE IF EXISTS customers CASCADE;

-- ---------------------------------------------------------------------
-- Справочник: клиенты
-- ---------------------------------------------------------------------
CREATE TABLE customers (
    customer_id     INTEGER PRIMARY KEY,
    full_name       VARCHAR(150),
    email           VARCHAR(150),
    phone           VARCHAR(50),
    birth_date      DATE,
    city            VARCHAR(100),
    registration_date DATE
);

-- ---------------------------------------------------------------------
-- Справочник: продукты
-- ---------------------------------------------------------------------
CREATE TABLE products (
    product_id      INTEGER PRIMARY KEY,
    product_name    VARCHAR(200),
    category        VARCHAR(100),
    price           NUMERIC(10,2),
    in_stock        BOOLEAN
);

-- ---------------------------------------------------------------------
-- Справочник: промо-акции
-- ---------------------------------------------------------------------
CREATE TABLE promotions (
    promo_id        INTEGER PRIMARY KEY,
    promo_name      VARCHAR(200),
    discount_pct    NUMERIC(5,2),
    start_date      DATE,
    end_date        DATE
);

-- ---------------------------------------------------------------------
-- Таблица фактов: заказы
-- НАМЕРЕННАЯ ОШИБКА ТИПА: customer_id хранится как VARCHAR, хотя
-- по смыслу это числовой идентификатор (id из customers).
-- Здесь же НЕТ внешних ключей (FK) намеренно — иначе нельзя было бы
-- вставить "битые" ссылки на несуществующие product_id/promo_id,
-- которые студентам нужно найти самостоятельно.
-- ---------------------------------------------------------------------
CREATE TABLE orders (
    order_id        INTEGER PRIMARY KEY,
    customer_id     VARCHAR(50),     -- !!! должно быть INTEGER
    product_id      INTEGER,
    promo_id        INTEGER,
    order_date      DATE,
    quantity        INTEGER,
    total_amount    NUMERIC(12,2)
);

COMMENT ON COLUMN orders.customer_id IS 'НЕ соответствует типу: хранится как VARCHAR вместо INTEGER';
