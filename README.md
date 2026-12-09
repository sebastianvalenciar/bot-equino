# Bot Equino — Equestrian Event Gamification Backend

Modular Python/Flask backend powering a real-time WhatsApp gamification platform for equestrian fairs and competitions (**El Encuentro Equino**).

## Core Features
- **Meta WhatsApp Cloud API Integration:** Webhook verification and inbound message ingestion (`routes/webhook.py`) with interactive buttons and list menus.
- **Asynchronous Priority Queueing:** Redis + RQ worker architecture separating latency-sensitive user interactions (`mensajes_whatsapp`) from heavy scoring jobs (`calculos_pesados`).
- **Transactional Integrity:** Centralized `session_scope` Unit of Work, Pydantic schema validation, and idempotent message deduplication (`processed_messages`).
- **Equestrian Gamification Engine:** Event registration (breeders, associations, stables), ordered category predictions with exact-match scoring, trivia, and Redis-cached live leaderboards with merit tie-breakers.
- **Admin CLI via WhatsApp:** Live category lifecycle, trivia triggers, and scoring controlled directly from WhatsApp admin commands.
- **Operational Readiness:** PostgreSQL + Alembic migrations, Docker Compose setup, k6 stress testing (`scripts/stress_test.js`), and `/health` check monitoring DB, Redis, and RQ backlog.

## Tech Stack
- **Backend:** Python, Flask, Gunicorn, SQLAlchemy, Alembic, Pydantic
- **Queue & Cache:** Redis, RQ (Redis Queue)
- **Database:** PostgreSQL (production) / SQLite WAL (local dev & testing)
- **Messaging:** Meta WhatsApp Cloud API

## Running Tests

    python -m pytest tests

Current suite covers admin command parsing, message handler transactions, health checks, and webhook verification (`25 passed, 1 skipped`).
