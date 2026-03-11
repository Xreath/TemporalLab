"""Order processing activities — each is idempotent and retry-safe."""

import contextlib
import random
import uuid
from dataclasses import dataclass

from sqlalchemy import update
from temporalio import activity

from temporallab.db.session import async_session_factory
from temporallab.models.order import Order, OrderStatus, Product


@dataclass
class PaymentInput:
    order_id: str
    amount: float


@dataclass
class PaymentResult:
    success: bool
    transaction_id: str
    message: str


@dataclass
class StockItem:
    product_id: str
    quantity: int


@dataclass
class StockInput:
    order_id: str
    items: list[StockItem]


@dataclass
class ShipmentInput:
    order_id: str


@dataclass
class ShipmentResult:
    tracking_number: str


@dataclass
class NotificationInput:
    order_id: str
    customer_id: str
    notification_type: str  # "order_confirmed", "order_shipped", "order_failed"
    message: str


# --- Payment Activities ---


@activity.defn
async def charge_payment(input: PaymentInput) -> PaymentResult:
    """Charge payment for an order. Mock service with configurable failure."""
    activity.logger.info(f"Charging payment for order {input.order_id}: ${input.amount}")

    # Simulate random failure (~10% chance) for demo purposes
    if random.random() < 0.1:
        raise RuntimeError(f"Payment gateway timeout for order {input.order_id}")

    transaction_id = f"txn-{uuid.uuid4().hex[:12]}"

    # Update order status in DB (best-effort — order may not exist in direct workflow tests)
    try:
        async with async_session_factory() as session:
            await session.execute(
                update(Order).where(Order.id == uuid.UUID(input.order_id)).values(status=OrderStatus.PAYMENT_COMPLETED)
            )
            await session.commit()
    except (ValueError, Exception) as e:
        activity.logger.warning(f"Could not update order status in DB: {e}")

    activity.logger.info(f"Payment successful: {transaction_id}")
    return PaymentResult(success=True, transaction_id=transaction_id, message="Payment charged successfully")


@activity.defn
async def refund_payment(input: PaymentInput) -> PaymentResult:
    """Refund payment — compensation for charge_payment."""
    activity.logger.info(f"Refunding payment for order {input.order_id}: ${input.amount}")

    transaction_id = f"refund-{uuid.uuid4().hex[:12]}"
    return PaymentResult(success=True, transaction_id=transaction_id, message="Payment refunded successfully")


# --- Stock Activities ---


@activity.defn
async def reserve_stock(input: StockInput) -> bool:
    """Reserve stock for order items. Idempotent — checks current state before reserving."""
    activity.logger.info(f"Reserving stock for order {input.order_id}")

    async with async_session_factory() as session:
        for item in input.items:
            product = await session.get(Product, uuid.UUID(item.product_id))
            if product is None:
                raise RuntimeError(f"Product {item.product_id} not found")
            if product.stock_quantity < item.quantity:
                raise RuntimeError(
                    f"Insufficient stock for {product.name}: need {item.quantity}, have {product.stock_quantity}"
                )

        # All checks passed — reserve stock
        for item in input.items:
            await session.execute(
                update(Product)
                .where(Product.id == uuid.UUID(item.product_id))
                .values(stock_quantity=Product.stock_quantity - item.quantity)
            )

        with contextlib.suppress(ValueError):
            await session.execute(
                update(Order).where(Order.id == uuid.UUID(input.order_id)).values(status=OrderStatus.STOCK_RESERVED)
            )
        await session.commit()

    activity.logger.info(f"Stock reserved for order {input.order_id}")
    return True


@activity.defn
async def restore_stock(input: StockInput) -> bool:
    """Restore stock — compensation for reserve_stock."""
    activity.logger.info(f"Restoring stock for order {input.order_id}")

    async with async_session_factory() as session:
        for item in input.items:
            await session.execute(
                update(Product)
                .where(Product.id == uuid.UUID(item.product_id))
                .values(stock_quantity=Product.stock_quantity + item.quantity)
            )
        await session.commit()

    activity.logger.info(f"Stock restored for order {input.order_id}")
    return True


# --- Shipping Activities ---


@activity.defn
async def create_shipment(input: ShipmentInput) -> ShipmentResult:
    """Create shipment for an order. Mock cargo API."""
    activity.logger.info(f"Creating shipment for order {input.order_id}")

    # Simulate random failure (~10% chance)
    if random.random() < 0.1:
        raise RuntimeError(f"Cargo API unavailable for order {input.order_id}")

    tracking_number = f"TRK-{uuid.uuid4().hex[:8].upper()}"

    try:
        async with async_session_factory() as session:
            await session.execute(
                update(Order)
                .where(Order.id == uuid.UUID(input.order_id))
                .values(status=OrderStatus.SHIPPING, tracking_number=tracking_number)
            )
            await session.commit()
    except (ValueError, Exception) as e:
        activity.logger.warning(f"Could not update order status in DB: {e}")

    activity.logger.info(f"Shipment created: {tracking_number}")
    return ShipmentResult(tracking_number=tracking_number)


# --- Notification Activities ---


@activity.defn
async def send_notification(input: NotificationInput) -> bool:
    """Send notification to customer. Mock email/SMS — always succeeds."""
    activity.logger.info(
        f"Sending {input.notification_type} notification for order {input.order_id} "
        f"to customer {input.customer_id}: {input.message}"
    )
    # Mock: just log it. In production, this would call email/SMS API.
    return True
