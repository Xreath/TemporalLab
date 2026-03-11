"""Temporal worker — registers workflows and activities, listens on task queue."""

import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

from temporallab.activities.order_activities import (
    charge_payment,
    create_shipment,
    refund_payment,
    reserve_stock,
    restore_stock,
    send_notification,
)
from temporallab.config import settings
from temporallab.workflows.order_workflow import OrderWorkflow


async def main() -> None:
    client = await Client.connect(settings.temporal_host)
    print(f"Connected to Temporal at {settings.temporal_host}")

    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[OrderWorkflow],
        activities=[
            charge_payment,
            refund_payment,
            reserve_stock,
            restore_stock,
            create_shipment,
            send_notification,
        ],
    )

    print(f"Worker listening on task queue: {settings.temporal_task_queue}")
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
