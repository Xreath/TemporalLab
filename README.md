# TemporalLab

Fault-tolerant e-commerce order management platform built with **Temporal** workflows.

Demonstrates durable workflow execution, Saga pattern compensation, signal-based approval, and worker crash recovery.

## Architecture

```
FastAPI REST API
  POST /api/orders         → Start OrderWorkflow
  GET  /api/orders/{id}/status → Temporal Query
  POST /api/orders/{id}/approve → Temporal Signal
        │
        │ Temporal Client
        ▼
Temporal Server (Docker)
  Workflow state durable — survives worker crashes
        │
        ▼
Temporal Worker (Python)
  OrderWorkflow
    ├── charge_payment()     → mock payment service
    ├── reserve_stock()      → PostgreSQL stock decrement
    ├── create_shipment()    → mock cargo API
    ├── send_notification()  → mock email/SMS
    ├── refund_payment()     → compensation (rollback)
    └── restore_stock()      → compensation (rollback)
        │
        ▼
PostgreSQL — Orders + Products + Stock
```

## Key Concepts Demonstrated

| Concept | Implementation |
|---------|---------------|
| **Workflow** | `OrderWorkflow` — entire order flow as a durable function |
| **Activity** | 6 activities, each idempotent and retry-safe |
| **Worker** | Separate stateless process — crash-proof |
| **Retry Policy** | max 3 attempts, exponential backoff |
| **Saga / Compensation** | Stock fails → restore stock → refund payment (reverse order) |
| **Signal** | Orders >= 1000 TL require manual approval via signal |
| **Query** | Real-time workflow state inspection |
| **Timeout** | 30s start-to-close timeout per activity |

## Setup

### Prerequisites
- Python 3.12+
- Docker

### Install & Run

```bash
# Install dependencies
uv venv .venv --python 3.12
source .venv/bin/activate
uv pip install -e ".[dev]"

# Start infrastructure
docker compose up -d

# Seed sample products
python -m temporallab.db.seed

# Start worker (separate terminal)
python -m temporallab.worker

# Start API (separate terminal)
uvicorn temporallab.api.app:app --reload
```

Temporal UI: http://localhost:8080

## Demo Scenarios

### 1. Normal Order
```bash
curl -X POST http://localhost:8000/api/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_id": "c1", "items": [{"product_id": "22222222-2222-2222-2222-222222222222", "quantity": 2}]}'
```
Result: Payment → Stock reserved → Shipment created → Notification sent → COMPLETED

### 2. High-Value Order (Signal)
```bash
# Create order >= 1000 TL
curl -X POST http://localhost:8000/api/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_id": "c1", "items": [{"product_id": "11111111-1111-1111-1111-111111111111", "quantity": 1}]}'

# Check status — AWAITING_APPROVAL
curl http://localhost:8000/api/orders/{id}/status

# Approve
curl -X POST http://localhost:8000/api/orders/{id}/approve
```

### 3. Saga Compensation
```bash
python -m temporallab.demo saga
```
Payment succeeds → Stock fails (invalid product) → Refund payment (compensation)

### 4. Worker Crash Recovery
```bash
# Step 1: Start workflow that waits for approval
python -m temporallab.demo crash

# Step 2: Kill the worker (Ctrl+C)
# Step 3: Restart worker: python -m temporallab.worker
# Step 4: Approve the workflow
python -m temporallab.demo approve order-crash-demo-001
```
Workflow survives worker death — resumes from exactly where it stopped.

### 5. Retry Policy
```bash
python -m temporallab.demo retry
```
Activities have 10% random failure. Retry policy (max 3, exponential backoff) handles transient errors.

## Tests

```bash
pytest tests/ -v
```

## Tech Stack

- **Python 3.12** + asyncio
- **Temporal** (temporalio SDK) — durable workflow execution
- **FastAPI** — REST API
- **PostgreSQL** + asyncpg — order & stock data
- **SQLAlchemy** async — ORM
- **pydantic-settings** — type-safe configuration

## Interview Talking Points

| Question | Answer |
|----------|--------|
| Why Temporal (not Celery/Airflow)? | Celery is just a task queue — no durable state. Airflow is DAG-based for batch. Temporal provides real workflow state management with crash recovery. |
| Why Saga pattern? | Distributed transactions (2PC) don't work in microservices. Saga defines compensation for each step — reverse undo on failure. |
| What happens on worker crash? | Nothing is lost. Workflow state lives in Temporal server. New worker picks up exactly where the old one stopped. |
| Signal vs polling? | Polling wastes resources and adds latency. Signals are event-driven, instant, and Temporal preserves the state. |
