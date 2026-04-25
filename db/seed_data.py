from __future__ import annotations

import asyncio
import os
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import asyncpg


DB_DSN = os.getenv("DB_DSN", "postgresql://dbuser:dbpass@localhost:5432/text2sql")
RANDOM_SEED = 42

PROVINCES = [
    ("Guangdong", ["Shenzhen", "Guangzhou", "Dongguan"], 1),
    ("Zhejiang", ["Hangzhou", "Ningbo", "Wenzhou"], 2),
    ("Jiangsu", ["Nanjing", "Suzhou", "Wuxi"], 2),
    ("Sichuan", ["Chengdu", "Mianyang"], 2),
    ("Hubei", ["Wuhan", "Yichang"], 2),
    ("Shandong", ["Jinan", "Qingdao"], 3),
]
CHANNELS = ["organic", "paid_ad", "referral"]
GENDERS = ["male", "female", "unknown"]
AGE_GROUPS = ["18-24", "25-34", "35-44", "45+"]
PAYMENT_METHODS = ["alipay", "wechat", "card"]
ORDER_STATUSES = ["pending", "paid", "shipped", "completed", "cancelled"]
REFUND_STATUSES = ["pending", "approved", "rejected", "completed"]
CAMPAIGN_TYPES = ["discount", "flash_sale", "coupon"]


@dataclass
class CategorySeed:
    name: str
    children: list[str]


CATEGORY_TREE = [
    CategorySeed("Electronics", ["Phones", "Laptops", "Accessories"]),
    CategorySeed("Home", ["Kitchen", "Cleaning", "Furniture"]),
    CategorySeed("Beauty", ["Skincare", "Makeup", "Fragrance"]),
    CategorySeed("Sports", ["Running", "Fitness", "Outdoor"]),
]


async def reset_tables(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        TRUNCATE TABLE
            trace.trace_records,
            system.messages,
            system.sessions,
            biz.order_campaigns,
            biz.refunds,
            biz.order_items,
            biz.orders,
            biz.users,
            biz.products,
            biz.campaigns,
            biz.categories
        RESTART IDENTITY CASCADE
        """
    )


async def seed_categories(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    category_rows: list[asyncpg.Record] = []
    for root in CATEGORY_TREE:
        parent = await conn.fetchrow(
            "INSERT INTO biz.categories (name) VALUES ($1) RETURNING category_id, name",
            root.name,
        )
        category_rows.append(parent)
        for child in root.children:
            inserted = await conn.fetchrow(
                """
                INSERT INTO biz.categories (name, parent_id)
                VALUES ($1, $2)
                RETURNING category_id, name
                """,
                child,
                parent["category_id"],
            )
            category_rows.append(inserted)
    return category_rows


async def seed_campaigns(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    campaigns = []
    base = datetime.now(UTC) - timedelta(days=120)
    for idx in range(8):
        started_at = base + timedelta(days=idx * 10)
        ended_at = started_at + timedelta(days=7)
        row = await conn.fetchrow(
            """
            INSERT INTO biz.campaigns (name, type, started_at, ended_at)
            VALUES ($1, $2, $3, $4)
            RETURNING campaign_id, name, type
            """,
            f"Campaign-{idx + 1}",
            random.choice(CAMPAIGN_TYPES),
            started_at,
            ended_at,
        )
        campaigns.append(row)
    return campaigns


async def seed_products(
    conn: asyncpg.Connection,
    categories: list[asyncpg.Record],
    count: int = 120,
) -> list[asyncpg.Record]:
    leaf_categories = [row for row in categories if row["name"] not in {item.name for item in CATEGORY_TREE}]
    products = []
    for idx in range(count):
        category = random.choice(leaf_categories)
        price = round(random.uniform(29, 3999), 2)
        row = await conn.fetchrow(
            """
            INSERT INTO biz.products (name, category_id, price, stock)
            VALUES ($1, $2, $3, $4)
            RETURNING product_id, name, category_id, price
            """,
            f"{category['name']}-SKU-{idx + 1}",
            category["category_id"],
            price,
            random.randint(20, 500),
        )
        products.append(row)
    return products


async def seed_users(conn: asyncpg.Connection, count: int = 800) -> list[asyncpg.Record]:
    users = []
    for idx in range(count):
        province, cities, tier = random.choice(PROVINCES)
        city = random.choice(cities)
        row = await conn.fetchrow(
            """
            INSERT INTO biz.users (
                username,
                email,
                gender,
                age_group,
                province,
                city,
                city_tier,
                channel,
                registered_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            RETURNING user_id, channel, city_tier
            """,
            f"user_{idx + 1}",
            f"user_{idx + 1}@demo.local",
            random.choice(GENDERS),
            random.choice(AGE_GROUPS),
            province,
            city,
            tier,
            random.choice(CHANNELS),
            datetime.now(UTC) - timedelta(days=random.randint(30, 720)),
        )
        users.append(row)
    return users


async def seed_orders(
    conn: asyncpg.Connection,
    users: list[asyncpg.Record],
    products: list[asyncpg.Record],
    campaigns: list[asyncpg.Record],
    count: int = 4000,
) -> None:
    for _ in range(count):
        user = random.choice(users)
        province, cities, tier = random.choice(PROVINCES)
        city = random.choice(cities)
        created_at = datetime.now(UTC) - timedelta(days=random.randint(1, 180))
        status = random.choices(
            ORDER_STATUSES,
            weights=[10, 20, 20, 35, 15],
            k=1,
        )[0]

        line_items = random.randint(1, 4)
        selected_products = random.sample(products, k=line_items)
        total_amount = 0.0
        item_payloads = []
        for product in selected_products:
            quantity = random.randint(1, 3)
            unit_price = float(product["price"])
            total_amount += quantity * unit_price
            item_payloads.append((product["product_id"], quantity, unit_price))

        discount_amount = round(total_amount * random.uniform(0, 0.18), 2)
        paid_amount = round(total_amount - discount_amount, 2)
        if status in {"pending", "cancelled"}:
            paid_amount_value = None
            paid_at = None
            completed_at = None
        else:
            paid_amount_value = paid_amount
            paid_at = created_at + timedelta(hours=random.randint(1, 48))
            completed_at = (
                paid_at + timedelta(days=random.randint(1, 10))
                if status == "completed"
                else None
            )

        order = await conn.fetchrow(
            """
            INSERT INTO biz.orders (
                user_id,
                order_status,
                total_amount,
                paid_amount,
                discount_amount,
                payment_method,
                province,
                city,
                city_tier,
                created_at,
                paid_at,
                completed_at,
                updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
            RETURNING order_id, order_status, paid_amount
            """,
            user["user_id"],
            status,
            round(total_amount, 2),
            paid_amount_value,
            discount_amount,
            random.choice(PAYMENT_METHODS),
            province,
            city,
            tier,
            created_at,
            paid_at,
            completed_at,
            datetime.now(UTC),
        )

        for product_id, quantity, unit_price in item_payloads:
            await conn.execute(
                """
                INSERT INTO biz.order_items (order_id, product_id, quantity, unit_price)
                VALUES ($1, $2, $3, $4)
                """,
                order["order_id"],
                product_id,
                quantity,
                unit_price,
            )

        if status in {"paid", "shipped", "completed"} and random.random() < 0.28:
            campaign = random.choice(campaigns)
            await conn.execute(
                """
                INSERT INTO biz.order_campaigns (order_id, campaign_id)
                VALUES ($1, $2)
                """,
                order["order_id"],
                campaign["campaign_id"],
            )

        if status == "completed" and random.random() < 0.08:
            refund_amount = round(float(order["paid_amount"]) * random.uniform(0.1, 1.0), 2)
            refund_status = random.choices(
                REFUND_STATUSES,
                weights=[10, 15, 10, 65],
                k=1,
            )[0]
            refund_created = completed_at or created_at
            refund_completed = (
                refund_created + timedelta(days=random.randint(1, 5))
                if refund_status == "completed"
                else None
            )
            await conn.execute(
                """
                INSERT INTO biz.refunds (
                    order_id,
                    amount,
                    reason,
                    refund_status,
                    created_at,
                    completed_at
                )
                VALUES ($1, $2, $3, $4, $5, $6)
                """,
                order["order_id"],
                refund_amount,
                random.choice(["quality", "delay", "regret", "other"]),
                refund_status,
                refund_created,
                refund_completed,
            )


async def main() -> None:
    random.seed(RANDOM_SEED)
    conn = await asyncpg.connect(DB_DSN)
    try:
        await reset_tables(conn)
        categories = await seed_categories(conn)
        campaigns = await seed_campaigns(conn)
        products = await seed_products(conn, categories)
        users = await seed_users(conn)
        await seed_orders(conn, users, products, campaigns)

        order_count = await conn.fetchval("SELECT COUNT(*) FROM biz.orders")
        refund_count = await conn.fetchval("SELECT COUNT(*) FROM biz.refunds")
        print(
            f"[OK] Seed finished | categories={len(categories)} products={len(products)} "
            f"users={len(users)} orders={order_count} refunds={refund_count}"
        )
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
