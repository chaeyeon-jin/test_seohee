# Multi-tenant SaaS Support Ticket Analysis System

## Problem Statement
Our company provides a support ticket management platform for multiple tenants. We need a production-ready backend system that can:
1. **Ingest** tickets from an external SaaS provider with pagination and idempotency.
2. **Classify** tickets based on urgency, sentiment, and actionability.
3. **Store** tickets efficiently in MongoDB with optimized indexing.
4. **Analyze** ticket data using high-performance database queries.
5. **Monitor** system health and dependencies.
6. **Audit** all ingestion processes for traceability.

---

## ⚠️ CRITICAL CONSTRAINTS (Spec)
To keep the challenge realistic and comparable across candidates, the following constraints are **MANDATORY**. These are the only hard rules we will use for pass/fail:

1.  **No External Retry Libraries**  
    Do NOT use `tenacity`, `backoff`, or any other retry library. Implement retry behaviour yourself using Python's standard `asyncio` primitives.

2.  **Database‑Centric Analytics**  
    The `/stats` endpoint must compute its metrics **inside MongoDB** (or within the database layer), not in Python loops over large result sets.
    - It should comfortably handle **10,000+ tickets** without breaching a roughly **2‑second** response budget in the provided `docker-compose` setup.
    - Solutions that repeatedly load full collections into memory or iterate over every document in Python will be treated as failing this requirement, even if they \"work\" on small data.

3.  **Manual Pagination**  
    You are expected to control pagination from your own code (looping over pages, handling termination, etc.). Avoid high‑level client helpers that hide pagination logic.

---

## Requirements (All Tasks are Mandatory)

### Task 1: Reliable Data Ingestion
- Implement `POST /ingest/run?tenant_id=...` to fetch tickets from the Mock External API.
- Ensure the system fetches all available data from the paginated external source.
- The ingestion process must be idempotent. Re-running ingestion for the same tenant should not result in duplicate records.

### Task 2: Classification Logic
Implement rule-based classification in `ClassifyService`:
- Determine **Urgency** (high/medium/low), **Sentiment** (negative/neutral/positive), and **Requires Action** (boolean).
- Use keywords such as "refund", "lawsuit", "urgent", "angry", "broken", "GDPR" to determine these values.

### Task 3: Advanced Analytics & Reporting
Design `GET /tenants/{tenant_id}/stats` so that it can be used to power a tenant‑level analytics dashboard.
- At a minimum, include: `total_tickets`, `by_status` (counts), `urgency_high_ratio`, and an `hourly_trend` of ticket creation over the last 24 hours.
- You should rely on MongoDB's aggregation capabilities (or equivalent DB‑side operators) rather than ad‑hoc Python post‑processing.
- Optionally, you may add richer analytics such as `top_keywords` or `at_risk_customers`.

### Task 4: Reliable Alerting & Retries
- When a ticket is classified as high priority, call the notification service: `POST http://mock-external-api:9000/notify`.
- The notification service is intentionally unstable (it may return 5xx responses or be slow). You are responsible for ensuring that high-priority notifications are successfully delivered without blocking the main ingestion flow.
- Implement a robust handling strategy that accounts for transient failures and maintains system availability.

### Task 5: System Health Monitoring
- Implement `GET /health` to report the status of the system and its critical dependencies. Return a non-200 status if any dependency is unavailable.

### Task 6: Ingestion Audit Logging
- Record the history of every ingestion run in an `ingestion_logs` collection.
- Logs must include timestamps, final status, and processing metrics. Traceability must be maintained even if the process fails.

### Task 7: Resource Management & Stability
- Ensure that your database connection handling and resource usage remain stable under sustained load (e.g., during high-volume ingestion and simultaneous analytics requests).
- The system should exhibit production-ready behavior, avoiding common pitfalls related to connection lifecycle and resource exhaustion.

### Debug Task A: Multi-tenant Isolation
- The ticket listing API must never leak data across tenants.
- Review your `/tickets` implementation and make sure that results are always scoped to the requested `tenant_id`, even when additional filters (status, urgency, source, pagination) are applied.

### Debug Task B: Classification Quality
- The provided rule-based classification is intentionally simplistic and contains edge cases.
- Review and refine `ClassifyService` so that:
  - obviously critical tickets (e.g., strong refund / chargeback / legal threat signals) are treated with appropriate urgency,
  - sentiment and `requires_action` remain consistent with your rule set.

## Getting Started
1. `cp .env.example .env`
2. `docker-compose up --build`
3. Run tests: `docker-compose exec app pytest`

---

## Follow-up Discussion (Interview)
During the live interview, we may ask you to:
- **Architecture & Design**: Discuss alternative designs for tenants with very different traffic patterns (e.g., massive spikes vs. steady flow).
- **Code Quality**: Review and critique a small piece of ingestion-related code provided during the session.
- **Resiliency**: Reason about failure and recovery scenarios around notification delivery and state consistency.
- **Operational Insight**: Analyze system logs to identify performance bottlenecks or production incidents.
