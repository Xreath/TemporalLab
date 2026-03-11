import uuid
from datetime import datetime

from pydantic import BaseModel

from temporallab.models.order import OrderStatus


class OrderItemRequest(BaseModel):
    product_id: uuid.UUID
    quantity: int


class CreateOrderRequest(BaseModel):
    customer_id: str
    items: list[OrderItemRequest]


class OrderItemResponse(BaseModel):
    product_id: uuid.UUID
    quantity: int
    unit_price: float

    model_config = {"from_attributes": True}


class OrderResponse(BaseModel):
    id: uuid.UUID
    customer_id: str
    status: OrderStatus
    total_amount: float
    tracking_number: str | None = None
    failure_reason: str | None = None
    items: list[OrderItemResponse] = []
    created_at: datetime

    model_config = {"from_attributes": True}


class ProductResponse(BaseModel):
    id: uuid.UUID
    name: str
    price: float
    stock_quantity: int

    model_config = {"from_attributes": True}


class WorkflowStatusResponse(BaseModel):
    order_id: uuid.UUID
    workflow_status: str
    order_status: OrderStatus
    tracking_number: str | None = None
    failure_reason: str | None = None
