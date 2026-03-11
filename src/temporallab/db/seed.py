"""Seed database with sample products."""

import asyncio
import uuid

from sqlalchemy import select

from temporallab.db.session import async_session_factory, engine
from temporallab.models.order import Base, Product

SAMPLE_PRODUCTS = [
    {"id": uuid.UUID("11111111-1111-1111-1111-111111111111"), "name": "Laptop", "price": 2500.00, "stock_quantity": 50},
    {"id": uuid.UUID("22222222-2222-2222-2222-222222222222"), "name": "Mouse", "price": 150.00, "stock_quantity": 200},
    {
        "id": uuid.UUID("33333333-3333-3333-3333-333333333333"),
        "name": "Keyboard",
        "price": 350.00,
        "stock_quantity": 150,
    },
    {
        "id": uuid.UUID("44444444-4444-4444-4444-444444444444"),
        "name": "Monitor",
        "price": 3000.00,
        "stock_quantity": 30,
    },
    {
        "id": uuid.UUID("55555555-5555-5555-5555-555555555555"),
        "name": "Headset",
        "price": 500.00,
        "stock_quantity": 100,
    },
]


async def seed() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session_factory() as session:
        result = await session.execute(select(Product))
        if result.scalars().first() is not None:
            print("Products already seeded.")
            return

        for p in SAMPLE_PRODUCTS:
            session.add(Product(**p))
        await session.commit()
        print(f"Seeded {len(SAMPLE_PRODUCTS)} products.")


if __name__ == "__main__":
    asyncio.run(seed())
