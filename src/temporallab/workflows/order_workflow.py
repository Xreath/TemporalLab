"""Order processing workflow with Saga compensation pattern."""

from dataclasses import dataclass, field
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from temporallab.activities.order_activities import (
        NotificationInput,
        PaymentInput,
        PaymentResult,
        ShipmentInput,
        ShipmentResult,
        StockInput,
        StockItem,
        charge_payment,
        create_shipment,
        refund_payment,
        reserve_stock,
        restore_stock,
        send_notification,
    )

ACTIVITY_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_attempts=3,
    maximum_interval=timedelta(seconds=30),
)

HIGH_VALUE_THRESHOLD = 1000.0


@dataclass
class OrderWorkflowInput:
    order_id: str
    customer_id: str
    items: list[StockItem]
    total_amount: float


@dataclass
class OrderWorkflowState:
    status: str = "PENDING"
    tracking_number: str | None = None
    failure_reason: str | None = None
    payment_charged: bool = False
    stock_reserved: bool = False
    approved: bool = False
    compensation_steps: list[str] = field(default_factory=list)


@workflow.defn
class OrderWorkflow:
    """Main order processing workflow with Saga compensation.

    Flow: [approve if high value] → charge payment → reserve stock → create shipment → notify
    Compensation (reverse): restore stock → refund payment → notify failure
    """

    def __init__(self) -> None:
        self.state = OrderWorkflowState()

    @workflow.run
    async def run(self, input: OrderWorkflowInput) -> OrderWorkflowState:
        # Step 0: High-value orders require approval via signal
        if input.total_amount >= HIGH_VALUE_THRESHOLD:
            self.state.status = "AWAITING_APPROVAL"
            workflow.logger.info(f"Order {input.order_id} requires approval (amount: ${input.total_amount})")
            await workflow.wait_condition(lambda: self.state.approved)
            workflow.logger.info(f"Order {input.order_id} approved")

        try:
            # Step 1: Charge payment
            self.state.status = "PAYMENT_PROCESSING"
            payment_result: PaymentResult = await workflow.execute_activity(
                charge_payment,
                PaymentInput(order_id=input.order_id, amount=input.total_amount),
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ACTIVITY_RETRY_POLICY,
            )
            self.state.payment_charged = True
            self.state.compensation_steps.append("refund_payment")
            workflow.logger.info(f"Payment charged: {payment_result.transaction_id}")

            # Step 2: Reserve stock
            self.state.status = "STOCK_RESERVING"
            stock_input = StockInput(order_id=input.order_id, items=input.items)
            await workflow.execute_activity(
                reserve_stock,
                stock_input,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ACTIVITY_RETRY_POLICY,
            )
            self.state.stock_reserved = True
            self.state.compensation_steps.append("restore_stock")
            workflow.logger.info("Stock reserved")

            # Step 3: Create shipment
            self.state.status = "SHIPPING"
            shipment_result: ShipmentResult = await workflow.execute_activity(
                create_shipment,
                ShipmentInput(order_id=input.order_id),
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ACTIVITY_RETRY_POLICY,
            )
            self.state.tracking_number = shipment_result.tracking_number
            workflow.logger.info(f"Shipment created: {shipment_result.tracking_number}")

            # Step 4: Send notification
            self.state.status = "COMPLETED"
            await workflow.execute_activity(
                send_notification,
                NotificationInput(
                    order_id=input.order_id,
                    customer_id=input.customer_id,
                    notification_type="order_shipped",
                    message=f"Your order has been shipped! Tracking: {shipment_result.tracking_number}",
                ),
                start_to_close_timeout=timedelta(seconds=10),
                retry_policy=ACTIVITY_RETRY_POLICY,
            )

            workflow.logger.info(f"Order {input.order_id} completed successfully")
            return self.state

        except Exception as e:
            workflow.logger.error(f"Order {input.order_id} failed: {e}")
            self.state.failure_reason = str(e)
            await self._compensate(input)
            return self.state

    async def _compensate(self, input: OrderWorkflowInput) -> None:
        """Run compensation steps in reverse order (Saga pattern)."""
        self.state.status = "COMPENSATING"
        workflow.logger.info(f"Starting compensation for order {input.order_id}: {self.state.compensation_steps}")

        # Reverse order compensation
        for step in reversed(self.state.compensation_steps):
            try:
                if step == "restore_stock":
                    await workflow.execute_activity(
                        restore_stock,
                        StockInput(order_id=input.order_id, items=input.items),
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=ACTIVITY_RETRY_POLICY,
                    )
                    workflow.logger.info("Stock restored (compensation)")
                elif step == "refund_payment":
                    await workflow.execute_activity(
                        refund_payment,
                        PaymentInput(order_id=input.order_id, amount=input.total_amount),
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=ACTIVITY_RETRY_POLICY,
                    )
                    workflow.logger.info("Payment refunded (compensation)")
            except Exception as comp_error:
                workflow.logger.error(f"Compensation step {step} failed: {comp_error}")

        # Notify customer about failure
        await workflow.execute_activity(
            send_notification,
            NotificationInput(
                order_id=input.order_id,
                customer_id=input.customer_id,
                notification_type="order_failed",
                message=f"Your order could not be processed: {self.state.failure_reason}",
            ),
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=ACTIVITY_RETRY_POLICY,
        )

        self.state.status = "COMPENSATED"
        workflow.logger.info(f"Compensation completed for order {input.order_id}")

    @workflow.signal
    async def approve(self) -> None:
        """Signal to approve a high-value order."""
        self.state.approved = True

    @workflow.query
    def get_status(self) -> OrderWorkflowState:
        """Query current workflow state."""
        return self.state
