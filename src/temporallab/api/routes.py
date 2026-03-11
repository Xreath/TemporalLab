"""FastAPI routes for order management."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from temporalio.client import Client, WorkflowExecutionStatus

from temporallab.activities.order_activities import StockItem
from temporallab.config import settings
from temporallab.db.session import get_session
from temporallab.models.order import Order, OrderItem, OrderStatus, Product
from temporallab.models.schemas import (
    CreateOrderRequest,
    OrderResponse,
    ProductResponse,
    WorkflowStatusResponse,
)
from temporallab.workflows.order_workflow import OrderWorkflow, OrderWorkflowInput, OrderWorkflowState

router = APIRouter()

_temporal_client: Client | None = None


async def get_temporal_client() -> Client:
    global _temporal_client
    if _temporal_client is None:
        _temporal_client = await Client.connect(settings.temporal_host)
    return _temporal_client


@router.post("/orders", response_model=OrderResponse)
async def create_order(
    request: CreateOrderRequest,
    session: AsyncSession = Depends(get_session),
) -> Any:
    """Create a new order and start the Temporal workflow."""
    # Validate products and calculate total
    total_amount = 0.0
    order_items: list[OrderItem] = []
    stock_items: list[StockItem] = []

    for item in request.items:
        product = await session.get(Product, item.product_id)
        if product is None:
            raise HTTPException(status_code=404, detail=f"Product {item.product_id} not found")
        if product.stock_quantity < item.quantity:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient stock for {product.name}: need {item.quantity}, have {product.stock_quantity}",
            )

        total_amount += float(product.price) * item.quantity
        order_items.append(
            OrderItem(product_id=item.product_id, quantity=item.quantity, unit_price=float(product.price))
        )
        stock_items.append(StockItem(product_id=str(item.product_id), quantity=item.quantity))

    # Create order in DB
    order = Order(
        customer_id=request.customer_id,
        total_amount=total_amount,
        status=OrderStatus.PENDING,
        items=order_items,
    )
    session.add(order)
    await session.commit()
    await session.refresh(order, ["items"])

    # Start Temporal workflow
    client = await get_temporal_client()
    workflow_input = OrderWorkflowInput(
        order_id=str(order.id),
        customer_id=request.customer_id,
        items=stock_items,
        total_amount=total_amount,
    )

    await client.start_workflow(
        OrderWorkflow.run,
        workflow_input,
        id=f"order-{order.id}",
        task_queue=settings.temporal_task_queue,
    )

    return order


@router.get("/orders/{order_id}/status", response_model=WorkflowStatusResponse)
async def get_order_status(order_id: uuid.UUID) -> Any:
    """Query the current workflow status for an order."""
    client = await get_temporal_client()
    workflow_id = f"order-{order_id}"

    try:
        handle = client.get_workflow_handle(workflow_id)
        desc = await handle.describe()

        # Query workflow state
        state: OrderWorkflowState = await handle.query(OrderWorkflow.get_status)

        status_map = {
            WorkflowExecutionStatus.RUNNING: "RUNNING",
            WorkflowExecutionStatus.COMPLETED: "COMPLETED",
            WorkflowExecutionStatus.FAILED: "FAILED",
            WorkflowExecutionStatus.CANCELED: "CANCELLED",
            WorkflowExecutionStatus.TERMINATED: "TERMINATED",
            WorkflowExecutionStatus.TIMED_OUT: "TIMED_OUT",
        }

        return WorkflowStatusResponse(
            order_id=order_id,
            workflow_status=status_map.get(desc.status, "UNKNOWN") if desc.status else "UNKNOWN",
            order_status=OrderStatus(state.status) if state.status in OrderStatus.__members__ else OrderStatus.PENDING,
            tracking_number=state.tracking_number,
            failure_reason=state.failure_reason,
        )
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Workflow not found for order {order_id}: {e}") from None


@router.post("/orders/{order_id}/approve")
async def approve_order(order_id: uuid.UUID) -> dict[str, str]:
    """Send approval signal to a high-value order workflow."""
    client = await get_temporal_client()
    workflow_id = f"order-{order_id}"

    try:
        handle = client.get_workflow_handle(workflow_id)
        await handle.signal(OrderWorkflow.approve)
        return {"message": f"Order {order_id} approved"}
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Workflow not found for order {order_id}: {e}") from None


@router.get("/orders", response_model=list[OrderResponse])
async def list_orders(session: AsyncSession = Depends(get_session)) -> Any:
    """List all orders."""
    result = await session.execute(select(Order).options(selectinload(Order.items)).order_by(Order.created_at.desc()))
    return result.scalars().all()


@router.get("/products", response_model=list[ProductResponse])
async def list_products(session: AsyncSession = Depends(get_session)) -> Any:
    """List all products with current stock."""
    result = await session.execute(select(Product).order_by(Product.name))
    return result.scalars().all()
