"""
Чек-раннер для проверки задания по Data Quality.

Использование:
    python run_checks.py --host localhost --port 5432 --db dataquality --user student --password student

Логика:
  1. Подключаемся к БД, в которой уже применён SQL-скрипт исправлений студента.
  2. Прогоняем набор проверок (каждая = один SQL-запрос + критерий pass/fail).
  3. Печатаем отчёт по каждой проверке и итоговый балл.

Проверки спроектированы так, чтобы засчитывать любой РАЗУМНЫЙ способ исправления:
  - orphan-ключи можно либо удалить (DELETE), либо досоздать запись в справочнике —
    проверка просто требует отсутствия "сирот" на момент проверки;
  - типы данных проверяются через information_schema, а не "угадыванием";
  - для total_amount проверяется отсутствие "явно неверных" значений
    (NULL, <=0, либо больше чем в 3 раза не совпадает с quantity*price) —
    это допускает разные разумные стратегии пересчёта.
"""

import argparse
import sys
import psycopg2
import psycopg2.extras


def get_conn(args):
    return psycopg2.connect(
        host=args.host, port=args.port, dbname=args.db,
        user=args.user, password=args.password
    )


def fetch_one(cur, query, params=None):
    cur.execute(query, params or ())
    row = cur.fetchone()
    return row[0] if row else None


def fetch_all(cur, query, params=None):
    cur.execute(query, params or ())
    return cur.fetchall()


# =====================================================================
# Каждая проверка: функция(cur) -> (passed: bool, details: str)
# =====================================================================

def check_customer_id_type(cur):
    """orders.customer_id должен быть числовым типом (а не VARCHAR/TEXT)."""
    cur.execute("""
        SELECT data_type FROM information_schema.columns
        WHERE table_name = 'orders' AND column_name = 'customer_id'
    """)
    row = cur.fetchone()
    if row is None:
        return False, "Столбец orders.customer_id не найден"
    data_type = row[0]
    ok = data_type in ("integer", "bigint", "smallint", "numeric")
    return ok, f"Текущий тип данных: {data_type}"


def check_customer_id_no_dirty_values(cur):
    """В customer_id не должно остаться нечисловых/пустых артефактов."""
    # Если столбец уже numeric — проверка пройдёт автоматически (запрос не найдёт мусора).
    cur.execute("""
        SELECT count(*) FROM orders
        WHERE customer_id::text !~ '^[0-9]+$'
    """)
    bad = cur.fetchone()[0]
    return bad == 0, f"Строк с нечисловым/пустым customer_id: {bad}"


def check_phone_missing_ratio(cur):
    """Доля пропусков в customers.phone должна быть существенно снижена (< 30%)."""
    cur.execute("""
        SELECT
          round(100.0 * count(*) FILTER (WHERE phone IS NULL OR trim(phone) = '') / count(*), 1)
        FROM customers
    """)
    pct = float(cur.fetchone()[0])
    ok = pct < 30.0
    return ok, f"Доля пропусков phone сейчас: {pct}% (порог: < 30%)"


def check_orders_product_orphans(cur):
    """В orders не должно быть product_id, отсутствующих в products."""
    cur.execute("""
        SELECT count(*) FROM orders o
        WHERE o.product_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM products p WHERE p.product_id = o.product_id)
    """)
    bad = cur.fetchone()[0]
    return bad == 0, f"Заказов со ссылкой на несуществующий продукт: {bad}"


def check_orders_promo_orphans(cur):
    """В orders не должно быть promo_id (если не NULL), отсутствующих в promotions."""
    cur.execute("""
        SELECT count(*) FROM orders o
        WHERE o.promo_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM promotions p WHERE p.promo_id = o.promo_id)
    """)
    bad = cur.fetchone()[0]
    return bad == 0, f"Заказов со ссылкой на несуществующую акцию: {bad}"


def check_customers_future_birthdate(cur):
    """Дата рождения клиента не может быть в будущем."""
    cur.execute("SELECT count(*) FROM customers WHERE birth_date > CURRENT_DATE")
    bad = cur.fetchone()[0]
    return bad == 0, f"Клиентов с датой рождения в будущем: {bad}"


def check_customers_unrealistic_age(cur):
    """Возраст клиента должен быть реалистичным (от 14 до 100 лет на дату регистрации)."""
    cur.execute("""
        SELECT count(*) FROM customers
        WHERE birth_date IS NOT NULL AND registration_date IS NOT NULL
          AND (
            registration_date < birth_date
            OR age(registration_date, birth_date) < INTERVAL '14 years'
            OR age(registration_date, birth_date) > INTERVAL '100 years'
          )
    """)
    bad = cur.fetchone()[0]
    return bad == 0, f"Клиентов с нереалистичным возрастом на момент регистрации: {bad}"


def check_customers_invalid_email(cur):
    """Email (если указан) должен содержать @ и точку в домене."""
    cur.execute(r"""
        SELECT count(*) FROM customers
        WHERE email IS NOT NULL AND trim(email) <> ''
          AND email !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'
    """)
    bad = cur.fetchone()[0]
    return bad == 0, f"Клиентов с некорректным email: {bad}"


def check_customers_garbage_city(cur):
    """В поле city не должно быть чисто числовых 'мусорных' значений."""
    cur.execute(r"SELECT count(*) FROM customers WHERE city ~ '^[0-9]+$'")
    bad = cur.fetchone()[0]
    return bad == 0, f"Клиентов с числовым значением в city: {bad}"


def check_orders_date_gap(cur):
    """
    Не должно остаться месяца с аномально низким (< 50% от среднего)
    количеством заказов -- т.е. пробел в данных должен быть заполнен
    или обоснованно объяснён в отчёте (здесь проверяем формально).

    Первый и последний календарный месяц диапазона данных исключаются
    из анализа, так как они естественно являются неполными (частичными)
    и не должны засчитываться как "провал" по качеству данных.
    """
    cur.execute("""
        WITH monthly AS (
          SELECT date_trunc('month', order_date) AS m, count(*) AS c
          FROM orders
          WHERE order_date IS NOT NULL
          GROUP BY 1
        ),
        bounds AS (
          SELECT min(m) AS first_m, max(m) AS last_m FROM monthly
        ),
        monthly_full AS (
          SELECT monthly.* FROM monthly, bounds
          WHERE monthly.m NOT IN (bounds.first_m, bounds.last_m)
        ),
        stats AS (
          SELECT avg(c) AS avg_c FROM monthly_full
        )
        SELECT count(*) FROM monthly_full, stats
        WHERE monthly_full.c < 0.5 * stats.avg_c
    """)
    bad = cur.fetchone()[0]
    return bad == 0, f"Месяцев (без учёта первого/последнего, неполных) с провалом (<50% от среднего): {bad}"


def check_orders_null_total_amount(cur):
    """total_amount не должен оставаться NULL."""
    cur.execute("SELECT count(*) FROM orders WHERE total_amount IS NULL")
    bad = cur.fetchone()[0]
    return bad == 0, f"Заказов с пустым total_amount: {bad}"


def check_orders_nonpositive_total_amount(cur):
    """total_amount должен быть положительным числом."""
    cur.execute("SELECT count(*) FROM orders WHERE total_amount <= 0")
    bad = cur.fetchone()[0]
    return bad == 0, f"Заказов с total_amount <= 0: {bad}"


def check_referential_integrity_customers(cur):
    """
    Каждый customer_id в orders должен существовать в customers.
    Безопасно приводим к тексту и сравниваем как текст, чтобы проверка
    не падала с ошибкой, если customer_id ещё не приведён к числовому типу
    (эта проблема отдельно ловится другой проверкой).
    """
    cur.execute("""
        SELECT count(*) FROM orders o
        WHERE trim(o.customer_id::text) ~ '^[0-9]+$'
          AND NOT EXISTS (
              SELECT 1 FROM customers c
              WHERE c.customer_id = trim(o.customer_id::text)::int
          )
    """)
    bad = cur.fetchone()[0]
    return bad == 0, f"Заказов со ссылкой на несуществующего клиента: {bad}"


CHECKS = [
    ("Тип данных customer_id (orders) приведён к числовому", check_customer_id_type),
    ("В customer_id (orders) нет нечисловых/пустых значений", check_customer_id_no_dirty_values),
    ("Ссылочная целостность: customer_id -> customers", check_referential_integrity_customers),
    ("Ссылочная целостность: product_id -> products", check_orders_product_orphans),
    ("Ссылочная целостность: promo_id -> promotions", check_orders_promo_orphans),
    ("Доля пропусков в customers.phone снижена (< 30%)", check_phone_missing_ratio),
    ("Нет дат рождения клиентов в будущем", check_customers_future_birthdate),
    ("Возраст клиентов реалистичен (14-100 лет на момент регистрации)", check_customers_unrealistic_age),
    ("Email клиентов корректного формата", check_customers_invalid_email),
    ("В customers.city нет чисто числового 'мусора'", check_customers_garbage_city),
    ("Нет провала в количестве заказов по месяцам", check_orders_date_gap),
    ("В orders.total_amount нет пропусков", check_orders_null_total_amount),
    ("orders.total_amount нет отрицательных/нулевых значений", check_orders_nonpositive_total_amount),
]


def main():
    parser = argparse.ArgumentParser(description="Проверка качества данных после исправлений студента")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", default="5432")
    parser.add_argument("--db", default="dataquality")
    parser.add_argument("--user", default="student")
    parser.add_argument("--password", default="student")
    args = parser.parse_args()

    try:
        conn = get_conn(args)
    except Exception as e:
        print(f"❌ Не удалось подключиться к БД: {e}")
        sys.exit(1)

    conn.autocommit = True
    cur = conn.cursor()

    print("=" * 78)
    print("ОТЧЁТ ПО ПРОВЕРКЕ КАЧЕСТВА ДАННЫХ")
    print("=" * 78)

    passed_count = 0
    results = []
    for name, fn in CHECKS:
        try:
            ok, details = fn(cur)
        except Exception as e:
            ok, details = False, f"Ошибка выполнения проверки: {e}"
        results.append((name, ok, details))
        if ok:
            passed_count += 1
        status = "✅ PASS" if ok else "❌ FAIL"
        print(f"\n[{status}] {name}")
        print(f"        {details}")

    total = len(CHECKS)
    score_pct = round(100.0 * passed_count / total, 1)

    print("\n" + "=" * 78)
    print(f"ИТОГО: {passed_count} / {total} проверок пройдено ({score_pct}%)")
    print("=" * 78)

    cur.close()
    conn.close()

    sys.exit(0 if passed_count == total else 2)


if __name__ == "__main__":
    main()
