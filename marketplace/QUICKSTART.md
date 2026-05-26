# Verita AI Marketplace — Quick Start

## Local Setup (5 minutes)

### 1. Start infrastructure
```bash
docker-compose up -d db redis
```

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Migrate database
```bash
python manage.py migrate
```

### 4. Seed test data (60 experts, 15 listings, 80+ applications)
```bash
python manage.py seed_data
```
Output shows all credentials. Key ones:
- Expert: `expert_001@verita-ai.com` / `expert123456`
- Client: `anthropic@verita-ai.com` / `client123456`
- Ops:    `ops@verita-ai.com` / `ops123456`

### 5. Run the server
```bash
python manage.py runserver
```

### 6. Run tests
```bash
pytest
```

### 7. Test with Postman
Import `postman/verita_marketplace.postman_collection.json` into Postman.
Set `BASE_URL = http://localhost:8000`.
Run the **Auth** folder first — it auto-saves tokens to collection variables.

---

## API Overview

| Method | Endpoint | Role | Description |
|--------|----------|------|-------------|
| POST | `/api/v1/auth/token/` | Any | Get JWT access token |
| POST | `/api/v1/accounts/experts/register/` | Public | Register new expert |
| GET/PATCH | `/api/v1/accounts/me/` | Expert | Own profile |
| GET | `/api/v1/marketplace/listings/` | Any auth | Browse open listings |
| POST | `/api/v1/marketplace/listings/` | Client | Create listing |
| POST | `/api/v1/marketplace/listings/{id}/apply/` | Expert | Apply to listing |
| GET | `/api/v1/marketplace/applications/` | Expert | My applications |
| POST | `/api/v1/marketplace/applications/{id}/withdraw/` | Expert | Withdraw |
| GET | `/api/v1/marketplace/recommendations/` | Expert | Ranked recommendations |
| GET | `/api/v1/marketplace/ops/listings/{id}/applications/` | Ops | Review applicants |
| PATCH | `/api/v1/marketplace/ops/applications/{id}/` | Ops | Advance application |
| POST | `/api/v1/scoring/submit/` | Client | Submit quality scores |
| GET | `/api/v1/scoring/leaderboard/` | Expert | View leaderboard |
| GET | `/api/v1/scoring/leaderboard/me/` | Expert | My rank |

---

## Stress Test (50k experts)

```bash
python manage.py seed_data --flush --experts 50000
```

With the partial indexes on `accounts_expert(domain, tier) WHERE status='active'`
and the materialized leaderboard, listing queries and recommendations stay fast
even at 50k experts.

---

## Architecture Notes

See `../system-design1.md` for the full design document with rationale for every decision.

Key patterns in this codebase:
- **Service layer**: All business logic in `apps/*/services.py`. Views and tasks only call services.
- **Transaction safety**: `select_for_update(nowait=True)` for status transitions, savepoints for bulk imports.
- **on_commit**: All Celery task dispatches after DB writes use `transaction.on_commit`.
- **Cursor pagination**: All list endpoints. Stable under concurrent writes.
- **Optimistic locking**: Score updates use a `version` field, not row locks.
- **Matching engine**: Pure Python, no DB access, fully unit-testable.
