"""Demo scenarios for TemporalLab — run with worker already started."""

import asyncio
import sys

from temporalio.client import Client

from temporallab.activities.order_activities import StockItem
from temporallab.config import settings
from temporallab.workflows.order_workflow import OrderWorkflow, OrderWorkflowInput, OrderWorkflowState


async def demo_saga_compensation() -> None:
    """Saga demo: payment succeeds, stock fails (invalid product) → compensation triggers."""
    print("\n=== SAGA COMPENSATION DEMO ===")
    print("Scenario: Payment will succeed, but stock reservation will fail (invalid product).")
    print("Expected: payment charged → stock fails → refund payment (compensation)\n")

    client = await Client.connect(settings.temporal_host)

    workflow_input = OrderWorkflowInput(
        order_id="saga-demo-001",
        customer_id="customer-saga",
        items=[StockItem(product_id="00000000-0000-0000-0000-000000000000", quantity=1)],  # non-existent product
        total_amount=500.0,
    )

    handle = await client.start_workflow(
        OrderWorkflow.run,
        workflow_input,
        id="order-saga-demo-001",
        task_queue=settings.temporal_task_queue,
    )
    print(f"Workflow started: {handle.id}")

    result: OrderWorkflowState = await handle.result()
    print(f"\nFinal status: {result.status}")
    print(f"Failure reason: {result.failure_reason}")
    print(f"Payment charged: {result.payment_charged}")
    print(f"Stock reserved: {result.stock_reserved}")
    print(f"Compensation steps executed: {result.compensation_steps}")

    if result.status == "COMPENSATED":
        print("\n✓ Saga compensation worked! Payment was refunded after stock failure.")
    else:
        print(f"\n✗ Unexpected status: {result.status}")


async def demo_worker_crash_recovery() -> None:
    """Worker crash demo: start workflow, instruction to kill worker, then restart."""
    print("\n=== WORKER CRASH RECOVERY DEMO ===")
    print("Scenario: Start a high-value order that waits for approval.")
    print("While waiting, kill the worker. Then restart worker and send approval.\n")

    client = await Client.connect(settings.temporal_host)

    workflow_input = OrderWorkflowInput(
        order_id="crash-demo-001",
        customer_id="customer-crash",
        items=[StockItem(product_id="22222222-2222-2222-2222-222222222222", quantity=1)],
        total_amount=5000.0,  # high value — will wait for approval
    )

    handle = await client.start_workflow(
        OrderWorkflow.run,
        workflow_input,
        id="order-crash-demo-001",
        task_queue=settings.temporal_task_queue,
    )
    print(f"Workflow started: {handle.id}")
    await asyncio.sleep(2)

    state: OrderWorkflowState = await handle.query(OrderWorkflow.get_status)
    print(f"Status: {state.status}")
    print()
    print(">>> NOW: Kill the worker process (Ctrl+C or kill PID)")
    print(">>> THEN: Restart the worker: python -m temporallab.worker")
    print(">>> THEN: Run this script with 'approve' argument to continue")
    print(">>>       python -m temporallab.demo approve order-crash-demo-001")


async def demo_approve(workflow_id: str) -> None:
    """Send approval signal and watch workflow complete."""
    print(f"\n=== SENDING APPROVAL TO {workflow_id} ===\n")

    client = await Client.connect(settings.temporal_host)
    handle = client.get_workflow_handle(workflow_id)

    state: OrderWorkflowState = await handle.query(OrderWorkflow.get_status)
    print(f"Current status: {state.status}")

    await handle.signal(OrderWorkflow.approve)
    print("Approval signal sent!")

    result: OrderWorkflowState = await handle.result()
    print(f"\nFinal status: {result.status}")
    print(f"Tracking number: {result.tracking_number}")

    if result.status == "COMPLETED":
        print("\n✓ Workflow completed after worker restart + approval!")
    else:
        print(f"\n✗ Unexpected status: {result.status}")


async def demo_retry() -> None:
    """Retry demo: activities have 10% random failure, retry policy handles it."""
    print("\n=== RETRY DEMO ===")
    print("Scenario: Run 5 orders. Activities have 10% random failure.")
    print("Retry policy (max 3 attempts, exponential backoff) handles transient failures.\n")

    client = await Client.connect(settings.temporal_host)

    results = []
    for i in range(5):
        workflow_input = OrderWorkflowInput(
            order_id=f"retry-demo-{i:03d}",
            customer_id=f"customer-retry-{i}",
            items=[StockItem(product_id="55555555-5555-5555-5555-555555555555", quantity=1)],
            total_amount=500.0,
        )
        handle = await client.start_workflow(
            OrderWorkflow.run,
            workflow_input,
            id=f"order-retry-demo-{i:03d}",
            task_queue=settings.temporal_task_queue,
        )
        results.append(handle)
        print(f"Started order-retry-demo-{i:03d}")

    print("\nWaiting for all workflows to complete...")
    for handle in results:
        state: OrderWorkflowState = await handle.result()
        print(f"  {handle.id}: {state.status} (tracking: {state.tracking_number or 'N/A'})")

    print("\n✓ All workflows finished. Check Temporal UI at http://localhost:8080 for retry attempts.")


async def main() -> None:
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python -m temporallab.demo saga        — Saga compensation demo")
        print("  python -m temporallab.demo crash       — Worker crash recovery demo (step 1)")
        print("  python -m temporallab.demo approve ID  — Approve workflow (step 2)")
        print("  python -m temporallab.demo retry       — Retry policy demo")
        return

    command = sys.argv[1]
    if command == "saga":
        await demo_saga_compensation()
    elif command == "crash":
        await demo_worker_crash_recovery()
    elif command == "approve":
        workflow_id = sys.argv[2] if len(sys.argv) > 2 else "order-crash-demo-001"
        await demo_approve(workflow_id)
    elif command == "retry":
        await demo_retry()
    else:
        print(f"Unknown command: {command}")


if __name__ == "__main__":
    asyncio.run(main())
