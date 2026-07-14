"""
Генератор учебного датасета с контролируемыми дефектами data quality.

Дефекты, которые закладываются:
1. orders.customer_id хранится как VARCHAR с "грязными" значениями
   (числа как строки, с пробелами, с префиксами 'CUST_', пустые строки)
2. customers.phone — более 50% NULL/пустых
3. orders.product_id / promo_id содержат значения, которых нет в справочниках
   (orphan keys) — справочник не покрывает все сущности из фактов
4. customers: логические ошибки (дата рождения в будущем, registration_date
   раньше birth_date, невалидный email, отрицательный возраст через birth_date)
5. orders.order_date: один период (конкретный месяц) почти без заказов
   (имитация сбоя выгрузки/пропуска данных)

Запуск: python generate.py
Результат: db/02_dirty_data.sql
"""

import random
from datetime import date, timedelta
from faker import Faker

random.seed(42)
fake = Faker("ru_RU")
Faker.seed(42)

N_CUSTOMERS = 350
N_PRODUCTS = 90
N_PROMOTIONS = 25
N_ORDERS = 1800

OUT_PATH = "/home/claude/project/db/02_dirty_data.sql"

CATEGORIES = ["Электроника", "Бытовая техника", "Одежда", "Обувь",
              "Продукты", "Книги", "Игрушки", "Спорттовары", "Косметика", "Мебель"]

CITIES = ["Москва", "Санкт-Петербург", "Новосибирск", "Екатеринбург",
          "Казань", "Нижний Новгород", "Челябинск", "Самара", "Омск", "Ростов-на-Дону"]


def esc(s):
    """Escape single quotes for SQL."""
    if s is None:
        return "NULL"
    return "'" + str(s).replace("'", "''") + "'"


def sql_val(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, date):
        return f"'{v.isoformat()}'"
    return esc(v)


# =====================================================================
# 1. CUSTOMERS — справочник клиентов (с логическими ошибками + пропусками)
# =====================================================================
customers = []
for cid in range(1, N_CUSTOMERS + 1):
    full_name = fake.name()
    city = random.choice(CITIES)

    # registration_date: за последние 5 лет
    reg_date = fake.date_between(start_date="-5y", end_date="today")

    # birth_date с логическими ошибками для части записей
    birth_date = fake.date_of_birth(minimum_age=18, maximum_age=75)

    error_roll = random.random()
    if error_roll < 0.04:
        # Ошибка: дата рождения в будущем
        birth_date = date.today() + timedelta(days=random.randint(30, 2000))
    elif error_roll < 0.08:
        # Ошибка: клиенту по дате рождения < 10 лет (нереалистично для покупателя)
        birth_date = date.today() - timedelta(days=random.randint(365, 365 * 9))
    elif error_roll < 0.11:
        # Ошибка: дата регистрации раньше даты рождения
        reg_date = birth_date - timedelta(days=random.randint(100, 1000))

    # email с ошибками
    email_roll = random.random()
    if email_roll < 0.06:
        # невалидный email (без @)
        email = fake.user_name() + "gmail.com"
    elif email_roll < 0.09:
        email = ""  # пустая строка вместо NULL — тоже проблема качества
    else:
        email = fake.email()

    # phone — более 50% пропусков (по условию задания)
    if random.random() < 0.62:
        phone = None
    else:
        phone = fake.phone_number()

    # city с логической ошибкой для небольшой части (мусорные значения)
    if random.random() < 0.03:
        city = str(random.randint(1, 999))  # город = число, явный мусор

    customers.append({
        "customer_id": cid,
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "birth_date": birth_date,
        "city": city,
        "registration_date": reg_date,
    })


# =====================================================================
# 2. PRODUCTS — справочник продуктов
# =====================================================================
products = []
for pid in range(1, N_PRODUCTS + 1):
    price = round(random.uniform(99, 49999), 2)
    products.append({
        "product_id": pid,
        "product_name": f"{fake.word().capitalize()} {fake.word()}",
        "category": random.choice(CATEGORIES),
        "price": price,
        "in_stock": random.random() > 0.15,
    })

# Намеренно: продукты с id выше N_PRODUCTS НЕ создаются —
# заказы будут ссылаться на product_id вне диапазона (orphan keys)
MAX_VALID_PRODUCT_ID = N_PRODUCTS


# =====================================================================
# 3. PROMOTIONS — справочник промо-акций
# =====================================================================
promotions = []
for promo_id in range(1, N_PROMOTIONS + 1):
    start = fake.date_between(start_date="-2y", end_date="-30d")
    end = start + timedelta(days=random.randint(7, 60))
    promotions.append({
        "promo_id": promo_id,
        "promo_name": f"Акция «{fake.word().capitalize()}»",
        "discount_pct": round(random.uniform(5, 50), 2),
        "start_date": start,
        "end_date": end,
    })

MAX_VALID_PROMO_ID = N_PROMOTIONS


# =====================================================================
# 4. ORDERS — таблица фактов (основной источник дефектов)
# =====================================================================

# Период заказов: 18 месяцев назад -> сегодня
order_period_start = date.today() - timedelta(days=18 * 30)
order_period_end = date.today()
total_days = (order_period_end - order_period_start).days

# "Провальный" месяц — почти без заказов (имитация сбоя выгрузки)
gap_start = order_period_start + timedelta(days=int(total_days * 0.4))
gap_end = gap_start + timedelta(days=28)


def random_order_date():
    """Возвращает дату заказа, избегая gap-периода в 95% случаев."""
    while True:
        d = order_period_start + timedelta(days=random.randint(0, total_days))
        if gap_start <= d <= gap_end:
            if random.random() < 0.95:  # 95% шанс пере-сэмплить -> почти нет заказов в gap
                continue
        return d


orders = []
for oid in range(1, N_ORDERS + 1):
    # --- customer_id с "грязными" представлениями (тип VARCHAR в схеме) ---
    real_customer_id = random.randint(1, N_CUSTOMERS)
    cid_roll = random.random()
    if cid_roll < 0.05:
        customer_id_repr = ""  # пустая строка
    elif cid_roll < 0.10:
        customer_id_repr = f" {real_customer_id} "  # с пробелами
    elif cid_roll < 0.14:
        customer_id_repr = f"CUST_{real_customer_id}"  # с префиксом
    elif cid_roll < 0.17:
        customer_id_repr = str(random.randint(N_CUSTOMERS + 1, N_CUSTOMERS + 500))  # orphan
    else:
        customer_id_repr = str(real_customer_id)

    # --- product_id: часть ссылается на несуществующие продукты ---
    if random.random() < 0.08:
        product_id = random.randint(MAX_VALID_PRODUCT_ID + 1, MAX_VALID_PRODUCT_ID + 50)
    else:
        product_id = random.randint(1, N_PRODUCTS)

    # --- promo_id: часть NULL (нет акции), часть ссылается на несуществующие ---
    promo_roll = random.random()
    if promo_roll < 0.55:
        promo_id = None  # заказ без акции — это нормально, не дефект
    elif promo_roll < 0.62:
        promo_id = random.randint(MAX_VALID_PROMO_ID + 1, MAX_VALID_PROMO_ID + 20)  # orphan
    else:
        promo_id = random.randint(1, N_PROMOTIONS)

    order_date = random_order_date()
    quantity = random.randint(1, 5)

    # total_amount — иногда NULL (пропуск), иначе примерно соответствует quantity*price
    if random.random() < 0.04:
        total_amount = None
    else:
        base_price = products[product_id - 1]["price"] if 1 <= product_id <= N_PRODUCTS else round(random.uniform(99, 49999), 2)
        total_amount = round(base_price * quantity, 2)

    orders.append({
        "order_id": oid,
        "customer_id": customer_id_repr,
        "product_id": product_id,
        "promo_id": promo_id,
        "order_date": order_date,
        "quantity": quantity,
        "total_amount": total_amount,
    })


# =====================================================================
# Запись в SQL-файл
# =====================================================================
def build_insert(table, rows, columns, batch_size=200):
    if not rows:
        return f"-- {table}: нет данных\n"
    lines = []
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        lines.append(f"INSERT INTO {table} ({', '.join(columns)}) VALUES")
        value_lines = []
        for row in batch:
            vals = ", ".join(sql_val(row[c]) for c in columns)
            value_lines.append(f"  ({vals})")
        lines.append(",\n".join(value_lines) + ";")
    return "\n".join(lines)


with open(OUT_PATH, "w", encoding="utf-8") as f:
    f.write("-- =====================================================================\n")
    f.write("-- УЧЕБНЫЙ ПРОЕКТ: DATA QUALITY\n")
    f.write("-- Наполнение таблиц намеренно испорченными данными\n")
    f.write("-- Сгенерировано автоматически, seed=42 (воспроизводимо)\n")
    f.write("-- =====================================================================\n\n")

    f.write("-- ---------------------------------------------------------------------\n")
    f.write("-- CUSTOMERS\n")
    f.write("-- ---------------------------------------------------------------------\n")
    f.write(build_insert(
        "customers", customers,
        ["customer_id", "full_name", "email", "phone", "birth_date", "city", "registration_date"]
    ))
    f.write("\n\n")

    f.write("-- ---------------------------------------------------------------------\n")
    f.write("-- PRODUCTS\n")
    f.write("-- ---------------------------------------------------------------------\n")
    f.write(build_insert(
        "products", products,
        ["product_id", "product_name", "category", "price", "in_stock"]
    ))
    f.write("\n\n")

    f.write("-- ---------------------------------------------------------------------\n")
    f.write("-- PROMOTIONS\n")
    f.write("-- ---------------------------------------------------------------------\n")
    f.write(build_insert(
        "promotions", promotions,
        ["promo_id", "promo_name", "discount_pct", "start_date", "end_date"]
    ))
    f.write("\n\n")

    f.write("-- ---------------------------------------------------------------------\n")
    f.write("-- ORDERS\n")
    f.write("-- ---------------------------------------------------------------------\n")
    f.write(build_insert(
        "orders", orders,
        ["order_id", "customer_id", "product_id", "promo_id", "order_date", "quantity", "total_amount"]
    ))
    f.write("\n")

print(f"Generated: {len(customers)} customers, {len(products)} products, "
      f"{len(promotions)} promotions, {len(orders)} orders")
print(f"Gap period (почти без заказов): {gap_start} -> {gap_end}")
print(f"Written to {OUT_PATH}")
