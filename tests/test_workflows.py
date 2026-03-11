"""Integration tests for Temporal workflows using mock activities."""

import uuid

import pytest
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from temporallab.activities.order_activities import (
    NotificationInput,
    PaymentInput,
    PaymentResult,
    ShipmentInput,
    ShipmentResult,
    StockInput,
    StockItem,
)
from temporallab.workflows.order_workflow import OrderWorkflow, OrderWorkflowInput, OrderWorkflowState

TASK_QUEUE = "test-order-processing"


# --- Mock Activities (no DB dependency) ---


@activity.defn(name="charge_payment")
async def mock_charge_payment(input: PaymentInput) -> PaymentResult:
    return PaymentResult(success=True, transaction_id="test-txn-001", message="Mock payment charged")


@activity.defn(name="refund_payment")
async def mock_refund_payment(input: PaymentInput) -> PaymentResult:
    return PaymentResult(success=True, transaction_id="test-refund-001", message="Mock payment refunded")


@activity.defn(name="reserve_stock")
async def mock_reserve_stock(input: StockInput) -> bool:
    for item in input.items:
        if item.product_id == "00000000-0000-0000-0000-000000000000":
            raise RuntimeError(f"Product {item.product_id} not found")
    return True


@activity.defn(name="restore_stock")
async def mock_restore_stock(input: StockInput) -> bool:
    return True


@activity.defn(name="create_shipment")
async def mock_create_shipment(input: ShipmentInput) -> ShipmentResult:
    return ShipmentResult(tracking_number="TRK-TEST-001")


@activity.defn(name="send_notification")
async def mock_send_notification(input: NotificationInput) -> bool:
    return True


MOCK_ACTIVITIES = [
    mock_charge_payment,
    mock_refund_payment,
    mock_reserve_stock,
    mock_restore_stock,
    mock_create_shipment,
    mock_send_notification,
]


@pytest.fixture
async def env():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        yield env


@pytest.fixture
async def worker(env: WorkflowEnvironment):
    async with Worker(
        env.client,
        task_queue=TASK_QUEUE,
        workflows=[OrderWorkflow],
        activities=MOCK_ACTIVITIES,
    ):
        yield env.client


async def test_normal_order_completes(worker):
    """Normal order (< 1000 TL) should complete without approval."""
    order_id = str(uuid.uuid4())

    result: OrderWorkflowState = await worker.execute_workflow(
        OrderWorkflow.run,
        OrderWorkflowInput(
            order_id=order_id,
            customer_id="test-customer",
            items=[StockItem(product_id="55555555-5555-5555-5555-555555555555", quantity=1)],
            total_amount=500.0,
        ),
        id=f"test-order-{order_id}",
        task_queue=TASK_QUEUE,
    )

    assert result.status == "COMPLETED"
    assert result.payment_charged is True
    assert result.stock_reserved is True
    assert result.tracking_number == "TRK-TEST-001"
    assert result.failure_reason is None


async def test_high_value_order_waits_for_approval(worker):
    """High-value order (>= 1000 TL) should wait for approval signal."""
    order_id = str(uuid.uuid4())

    handle = await worker.start_workflow(
        OrderWorkflow.run,
        OrderWorkflowInput(
            order_id=order_id,
            customer_id="test-customer",
            items=[StockItem(product_id="55555555-5555-5555-5555-555555555555", quantity=1)],
            total_amount=5000.0,
        ),
        id=f"test-order-{order_id}",
        task_queue=TASK_QUEUE,
    )

    # Query status — should be awaiting approval
    state: OrderWorkflowState = await handle.query(OrderWorkflow.get_status)
    assert state.status == "AWAITING_APPROVAL"
    assert state.approved is False

    # Send approval signal
    await handle.signal(OrderWorkflow.approve)

    # Wait for completion
    result: OrderWorkflowState = await handle.result()
    assert result.status == "COMPLETED"
    assert result.payment_charged is True
    assert result.approved is True


async def test_saga_compensation_on_stock_failure(worker):
    """When stock reservation fails, payment should be refunded (saga compensation)."""
    order_id = str(uuid.uuid4())

    result: OrderWorkflowState = await worker.execute_workflow(
        OrderWorkflow.run,
        OrderWorkflowInput(
            order_id=order_id,
            customer_id="test-customer",
            items=[StockItem(product_id="00000000-0000-0000-0000-000000000000", quantity=1)],
            total_amount=500.0,
        ),
        id=f"test-order-{order_id}",
        task_queue=TASK_QUEUE,
    )

    assert result.status == "COMPENSATED"
    assert result.payment_charged is True
    assert result.stock_reserved is False
    assert "refund_payment" in result.compensation_steps
    assert result.failure_reason is not None


async def test_query_returns_current_state(worker):
    """Query should return the current workflow state."""
    order_id = str(uuid.uuid4())

    handle = await worker.start_workflow(
        OrderWorkflow.run,
        OrderWorkflowInput(
            order_id=order_id,
            customer_id="test-customer",
            items=[StockItem(product_id="55555555-5555-5555-5555-555555555555", quantity=1)],
            total_amount=2000.0,  # high value — will wait
        ),
        id=f"test-order-{order_id}",
        task_queue=TASK_QUEUE,
    )

    state: OrderWorkflowState = await handle.query(OrderWorkflow.get_status)
    assert state.status == "AWAITING_APPROVAL"
    assert state.tracking_number is None

    # Approve and let it complete
    await handle.signal(OrderWorkflow.approve)
    result: OrderWorkflowState = await handle.result()
    assert result.tracking_number == "TRK-TEST-001"
