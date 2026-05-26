# Verita AI — Senior Back-End Engineer: System Design

---

## 1. Platform Context, Constraints and Reason for System Design Decision

Verita AI is a **two-sided AI talent marketplace**: domain experts (engineers, creatives, finance
professionals) on one side, and frontier AI labs (Anthropic, OpenAI, etc.) on the other. The
platform routes experts to data training projects that match their skill profile, measures their
output quality, rewards top performers, and manages the full lifecycle from application through
contract to payment.

The right architecture is a **well-structured Django monolith** with Celery workers. 
Microservices would impose coordination overhead that reduces velocity without delivering 
real benefits at this scale. The goal is to draw clean domain boundaries *inside* the 
monolith so extraction later is effective rather than a full overwrite.

---

## 2. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         CLIENT LAYER                            │
│           Web App (React)  ·  Mobile (future)                   │
└─────────────────────────────┬───────────────────────────────────┘
                              │ HTTPS
┌─────────────────────────────▼───────────────────────────────────┐
│                    LOAD BALANCER (AWS ALB)                       │
└──────────┬──────────────────────────────────────┬───────────────┘
           │                                      │
┌──────────▼──────────┐                ┌──────────▼──────────┐
│   Django App Tier   │                │   Django App Tier   │
│  (AWS EB Web Tier)  │                │  (AWS EB Web Tier)  │
│                     │                │                     │
│  DRF REST API       │                │  DRF REST API       │
│  Auth + Permissions │                │  Auth + Permissions │
│  Service Layer      │                │  Service Layer      │
└──────────┬──────────┘                └──────────┬──────────┘
           │                                      │
           └──────────────────┬───────────────────┘
                              │
           ┌──────────────────▼───────────────────┐
           │        PostgreSQL (AWS RDS)           │
           │   Primary (writes) + Read Replica     │
           │   (leaderboards, reporting queries)   │
           └──────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│                    ASYNC WORKER TIER (Celery)                    │
│           AWS EB Worker Tier  ·  Redis Broker (ElastiCache)     │
│                                                                  │
│  • Periodic Calendly syncs          • Insightful data pulls      │
│  • Deferred reminder sends          • Resume parse jobs          │
│  • No-show refetch windows          • Score recomputation        │
│  • Stripe webhook processing        • Referral attribution       │
└──────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│                    SUPPORTING INFRASTRUCTURE                     │
│  Redis (ElastiCache)   S3 (contracts, resumes)                  │
│  AWS Secrets Manager   CloudWatch (logs + metrics)              │
│  SQS (dead-letter queue for failed tasks)                       │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│                       THIRD-PARTY INTEGRATIONS                  │
│  Postmark (email)  ·  Calendly (scheduling)  ·  Stripe (pay)   │
│  Insightful (analytics)  ·  Anthropic API (resume parsing)      │
└─────────────────────────────────────────────────────────────────┘
```

**Why this Design:**

- **AWS Elastic Beanstalk** over ECS/K8s at seed: EB handles auto-scaling, rolling deploys,
  health checks, and log aggregation with near-zero ops overhead. Kubernetes is operationally
  complex and requires dedicated DevOps which can be a future addition as we scale
- **Single PostgreSQL primary + one read replica**: writes on primary, expensive read-heavy
  queries (leaderboard, admin dashboards) routed to replica. There is no need for separate OLAP at this
  scale.
- **Redis via ElastiCache** serves dual purpose: Celery message broker and application cache.
  Two logical databases within the same cluster (db=0 for Celery, db=1 for app cache).
- **SQS as dead-letter queue**: Celery tasks that exhaust retries are pushed to SQS DLQ for
  human inspection rather than silently dropped.

---

## 3. Domain Design (Django App Boundaries)

The monolith is organized into discrete Django apps, each owning its models, services, and
APIs. No app imports models from another as cross-domain access goes through service functions
or signals

```
verita/
├── apps/
│   ├── accounts/          # Expert profiles, AI lab clients, auth
│   ├── marketplace/       # Project listings, applications, matching engine
│   ├── onboarding/        # Application → contract → active lifecycle
│   ├── scoring/           # Quality scores, leaderboards, progression
│   ├── referrals/         # Referral codes, attribution, rewards
│   ├── notifications/     # Notification preferences, event dispatch
│   ├── reminders/         # Scheduled reminder sends, retry logic
│   ├── contracts/         # Contract generation, signing, storage
│   └── integrations/      # Calendly, Insightful, Anthropic, Stripe
├── services/              # Cross-domain orchestration (thin, no models)
├── tasks/                 # Celery task definitions (thin wrappers over services)
└── api/                   # DRF router, versioning, shared serializers
```

**The service layer rule**: Views and Celery tasks call service functions. Service functions
call ORM methods. ORM methods never call services. This creates a testable, side-effect-free
core that doesn't depend on HTTP or task queue infrastructure.

---

## 4. Core Data Model and Schema

### 4.1 Accounts Domain

```sql
-- Expert user profile
CREATE TABLE accounts_expert (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES auth_user(id),
    status          VARCHAR(20) NOT NULL DEFAULT 'pending',
                    -- pending | active | suspended | churned
    domain          VARCHAR(50) NOT NULL,
                    -- engineering | finance | creative | legal | e.t.c
    skill_vector    JSONB NOT NULL DEFAULT '{}',
                    -- {"python": 0.9, "machine_learning": 0.85, e.t.c
                    -- populated by Anthropic resume parser
    tier            VARCHAR(20) NOT NULL DEFAULT 'standard',
                    -- standard | verified | elite
    referral_code   VARCHAR(16) UNIQUE NOT NULL,
    referred_by_id  UUID REFERENCES accounts_expert(id),
    resume_s3_key   TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_expert_domain_tier ON accounts_expert(domain, tier)
    WHERE status = 'active';
-- Partial index: only active experts are ever matched to listings

CREATE INDEX idx_expert_skill_vector ON accounts_expert USING GIN(skill_vector);
-- GIN index for JSONB containment queries (@> operator)

-- AI Lab client profile
CREATE TABLE accounts_client (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(255) NOT NULL,  -- "Anthropic", "OpenAI"
    contract_tier   VARCHAR(20) NOT NULL,   -- starter | growth | enterprise
    api_key_hash    TEXT NOT NULL,          -- hashed key for client API access
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

**Why UUID primary keys over serial integers**: Marketplace platforms need to expose IDs in
URLs and APIs. Integer IDs leak business metrics (like the 1000th user, 5000th listing). UUIDs
are also safe to generate at the application layer without a DB round-trip, which matters for
bulk inserts and distributed workflows.

**Why JSONB for skill_vector**: Expert skills are a sparse, evolving set. A fixed schema would
require migrations every time a new skill domain is added. JSONB with a GIN index gives us
flexible containment queries (`skill_vector @> '{"python": 0}'`) without sacrificing query
performance. The float values represent proficiency scores derived from resume parsing.

### 4.2 Marketplace Domain

```sql
-- Project listing posted by an AI lab client
CREATE TABLE marketplace_listing (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id       UUID NOT NULL REFERENCES accounts_client(id),
    title           VARCHAR(255) NOT NULL,
    description     TEXT NOT NULL,
    required_skills JSONB NOT NULL DEFAULT '{}',
                    -- {"python": 0.7, "machine_learning": 0.6}
                    -- minimum thresholds for matching
    required_domain VARCHAR(50) NOT NULL,
    required_tier   VARCHAR(20) NOT NULL DEFAULT 'standard',
    pay_rate        NUMERIC(10,2) NOT NULL,
    pay_type        VARCHAR(20) NOT NULL,  -- hourly | per_task | fixed
    capacity        INTEGER NOT NULL,      -- max concurrent experts
    status          VARCHAR(20) NOT NULL DEFAULT 'draft',
                    -- draft | open | paused | closed | archived
    closes_at       TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_listing_open_domain ON marketplace_listing(required_domain, required_tier)
    WHERE status = 'open';

-- Expert application to a listing
CREATE TABLE marketplace_application (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    expert_id       UUID NOT NULL REFERENCES accounts_expert(id),
    listing_id      UUID NOT NULL REFERENCES marketplace_listing(id),
    status          VARCHAR(20) NOT NULL DEFAULT 'applied',
                    -- applied | screening | interview_scheduled |
                    -- accepted | rejected | withdrawn | no_show
    match_score     NUMERIC(5,4),   -- 0.0000 to 1.0000, computed by matching engine
    calendly_event_uri TEXT,        -- set when interview scheduled
    rejection_reason VARCHAR(100),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_application UNIQUE (expert_id, listing_id)
    -- One application per expert per listing. Enforced at DB level.
);

CREATE INDEX idx_application_listing_status ON marketplace_application(listing_id, status);
CREATE INDEX idx_application_expert_status ON marketplace_application(expert_id, status);
```

### 4.3 Scoring Domain

```sql
-- Composite quality score for an expert on a specific project
CREATE TABLE scoring_expertscore (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    expert_id       UUID NOT NULL REFERENCES accounts_expert(id),
    listing_id      UUID NOT NULL REFERENCES marketplace_listing(id),
    accuracy_score  NUMERIC(5,4),     -- output correctness (0-1)
    speed_score     NUMERIC(5,4),     -- tasks completed vs expected rate
    consistency_score NUMERIC(5,4),   -- variance in quality over time
    composite_score NUMERIC(5,4),     -- weighted aggregate
    tasks_completed INTEGER NOT NULL DEFAULT 0,
    version         INTEGER NOT NULL DEFAULT 1,  -- for optimistic locking
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_expert_listing_score UNIQUE (expert_id, listing_id)
);

-- Global leaderboard snapshot (materialized periodically, not live)
CREATE TABLE scoring_leaderboard (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    expert_id       UUID NOT NULL REFERENCES accounts_expert(id),
    domain          VARCHAR(50) NOT NULL,
    global_rank     INTEGER NOT NULL,
    domain_rank     INTEGER NOT NULL,
    composite_score NUMERIC(5,4) NOT NULL,
    percentile      NUMERIC(5,2),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_leaderboard_expert_domain UNIQUE (expert_id, domain)
);

CREATE INDEX idx_leaderboard_domain_rank ON scoring_leaderboard(domain, domain_rank)
    WHERE created_at > NOW() - INTERVAL '1 hour';
-- Partial index: only current leaderboard data. Stale data excluded automatically.
```

**Why a separate leaderboard snapshot table**: Computing real-time global rankings with
`RANK() OVER (...)` on thousands of experts on every request is a scan under load. The
leaderboard is computed by a Celery task every 15 minutes, written to this table, and served
from there. Expert scores update in real-time; the leaderboard ranking is eventually consistent
(15-min lag). This is the right tradeoff as no user expects their rank to update to the second.

### 4.4 Referrals Domain

```sql
CREATE TABLE referrals_referral (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    referrer_id     UUID NOT NULL REFERENCES accounts_expert(id),
    referred_id     UUID NOT NULL REFERENCES accounts_expert(id),
    code            VARCHAR(16) NOT NULL,
    status          VARCHAR(20) NOT NULL DEFAULT 'pending',
                    -- pending | qualified | rewarded | expired
    -- qualified = referred expert completes first paid task
    qualified_at    TIMESTAMPTZ,
    reward_amount   NUMERIC(10,2),
    reward_paid_at  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_referral_pair UNIQUE (referrer_id, referred_id)
);

CREATE INDEX idx_referral_code ON referrals_referral(code);
CREATE INDEX idx_referral_referrer_status ON referrals_referral(referrer_id, status);
```

### 4.5 Notifications & Reminders

```sql
-- Notification event log (append-only, never update)
CREATE TABLE notifications_event (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    expert_id       UUID NOT NULL REFERENCES accounts_expert(id),
    event_type      VARCHAR(100) NOT NULL,
                    -- application.accepted | score.updated | referral.qualified | ...
    payload         JSONB NOT NULL DEFAULT '{}',
    channel         VARCHAR(20) NOT NULL,  -- email | in_app | push
    status          VARCHAR(20) NOT NULL DEFAULT 'pending',
                    -- pending | sent | failed | suppressed
    postmark_message_id TEXT,             -- for dedup and tracking
    idempotency_key TEXT UNIQUE NOT NULL, -- prevents double-send on retry
    send_after      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent_at         TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_notification_pending ON notifications_event(send_after)
    WHERE status = 'pending';
-- Celery poller uses this index to efficiently find due notifications

CREATE TABLE notifications_preference (
    expert_id       UUID PRIMARY KEY REFERENCES accounts_expert(id),
    email_enabled   BOOLEAN NOT NULL DEFAULT TRUE,
    digest_enabled  BOOLEAN NOT NULL DEFAULT FALSE,  -- daily digest vs real-time
    quiet_hours_start TIME,
    quiet_hours_end   TIME,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 5. API Layer Design

### 5.1 Versioning and Structure

```
/api/v1/
  accounts/
    /me/                    GET, PATCH
    /me/resume/             POST (upload, triggers parse job)
    /experts/{id}/          GET (public profile)
  marketplace/
    /listings/              GET (list, with filters), POST (client only)
    /listings/{id}/         GET, PATCH (partial update)
    /listings/{id}/apply/   POST (expert applies)
    /applications/          GET (expert's own applications)
    /applications/{id}/     GET, PATCH (withdraw, status update)
  scoring/
    /me/scores/             GET (expert's scores per project)
    /leaderboard/           GET (domain leaderboard, paginated)
  referrals/
    /me/referrals/          GET
    /referrals/validate/    POST (check code before signup)
  admin/
    /experts/               GET, PATCH (ops team manages experts)
    /listings/              Full CRUD
    /applications/          Full CRUD + status transitions
```

### 5.2 Permission Architecture

Custom DRF permission classes enforce role-based access. Three actor types: Expert, Client,
and Ops (internal admin). Never use boolean flags on the user model i  use a proper role field.

```python
# apps/accounts/permissions.py

class IsExpert(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.role == "expert"
            and request.user.expert.status == "active"
        )

class IsClient(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == "client"

class IsOps(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == "ops"

class IsOwnerOrOps(BasePermission):
    """Object-level: expert can only touch their own records."""
    def has_object_permission(self, request, view, obj):
        if request.user.role == "ops":
            return True
        return obj.expert_id == request.user.expert.id
```

### 5.3 Partial Update Semantics

The `partial-update semantics` PATCH endpoints accept only the fields the caller 
wants to change, without requiring the full object. DRF handles this with 
`partial=True` on the serializer, but the service layer must be careful about
which fields are allowed to change per status.

```python
# apps/marketplace/serializers.py

class ApplicationPatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Application
        fields = ["status"]  # Only status is client-patchable

    def validate_status(self, value):
        allowed_transitions = {
            "applied": ["withdrawn"],
            # Only the expert can withdraw their own application
        }
        current = self.instance.status
        if value not in allowed_transitions.get(current, []):
            raise serializers.ValidationError(
                f"Cannot transition from '{current}' to '{value}'"
            )
        return value
```

### 5.4 Pagination

All list endpoints use cursor-based pagination, not page-number pagination. Page-number
pagination is broken on high-write datasets — if 10 items are inserted between page 1 and
page 2 requests, the user sees duplicates. Cursor pagination is stable regardless of
concurrent writes.

```python
# api/pagination.py
from rest_framework.pagination import CursorPagination

class StandardCursorPagination(CursorPagination):
    page_size = 25
    max_page_size = 100
    ordering = "-created_at"
```

---

## 6. Matching Engine

The matching engine is the core IP of the platform. It takes an expert's profile and returns
a ranked list of listings (or vice versa: given a listing, rank the expert pool). At seed
stage this should be PostgreSQL-native. A purpose-built vector DB (Pinecone, Weaviate) adds
operational complexity before we have the query volume to justify it which is an overkill

### 6.1 Skill Overlap Scoring

```python
# apps/marketplace/services/matching.py

def compute_match_score(expert: Expert, listing: Listing) -> Decimal:
    """
    Computes a normalized match score between an expert and a listing.
    Uses weighted cosine-style overlap over skill JSONB fields.
    """
    required: dict = listing.required_skills       # {"python": 0.7, "ml": 0.6}
    expert_skills: dict = expert.skill_vector      # {"python": 0.9, "ml": 0.4, ...}

    if not required:
        return Decimal("0.5")  # Unspecified requirements = neutral match

    score_sum = Decimal("0")
    weight_sum = Decimal("0")

    for skill, min_threshold in required.items():
        expert_level = Decimal(str(expert_skills.get(skill, 0)))
        weight = Decimal(str(min_threshold))  # weight by how much the listing cares

        # Skills below the minimum threshold score 0, above scale linearly
        if expert_level >= Decimal(str(min_threshold)):
            contribution = min(expert_level, Decimal("1.0"))
        else:
            contribution = Decimal("0")

        score_sum += contribution * weight
        weight_sum += weight

    if weight_sum == 0:
        return Decimal("0")

    raw_score = score_sum / weight_sum

    # Tier bonus: elite experts get a lift for verified quality signal
    tier_multiplier = {"standard": 1.0, "verified": 1.05, "elite": 1.10}
    adjusted = raw_score * Decimal(str(tier_multiplier.get(expert.tier, 1.0)))

    return min(adjusted, Decimal("1.0"))
```

### 6.2 Listing Recommendations Query

```python
# Efficient PostgreSQL query using JSONB and partial indexes
# Returns open listings where expert meets minimum skill thresholds

def get_recommended_listings(expert: Expert) -> QuerySet:
    from django.db.models import FloatField
    from django.db.models.expressions import RawSQL

    return (
        Listing.objects
        .filter(status="open", required_domain=expert.domain)
        # Skill containment: all required keys exist in expert's skill_vector
        # (threshold enforcement done in Python post-fetch for top N candidates)
        .filter(required_skills__has_any_keys=list(expert.skill_vector.keys()))
        .exclude(
            # Exclude listings the expert already applied to
            applications__expert_id=expert.id
        )
        .select_related("client")
        .order_by("-pay_rate", "-created_at")[:50]
        # Fetch top 50 by pay rate, then rank by match score in Python
        # Avoids expensive per-row score computation in SQL
    )
```

**Why not compute match score in SQL**: PostgreSQL can do it, but the expression becomes a
full table scan with complex JSONB arithmetic. Instead: filter down to a candidate set using
indexed conditions (domain, status, skill key presence), then score in Python. At 50-100
candidates this is faster and the logic stays readable and testable.

---

## 7. Transaction Safety and Concurrency

This is a very crucial design strategy to get right as a marketplace has
several hard concurrency problems.

### 7.1 Compare-and-Swap Status Transitions

The canonical bug: two Celery tasks both read an application in status `applied`, both try
to move it to `screening`. Without locking, both succeed and the expert gets two interview
invitations. The solution is a compare-and-swap at the database level.

```python
# apps/marketplace/services/application_service.py

from django.db import transaction, IntegrityError

def advance_application_to_screening(application_id: UUID) -> Application:
    """
    Atomically transitions an application from 'applied' to 'screening'.
    Only one concurrent caller wins. Others get ApplicationAlreadyAdvanced.
    """
    with transaction.atomic():
        # SELECT FOR UPDATE acquires a row-level lock.
        # NOWAIT means fail immediately if another transaction holds the lock,
        # rather than queuing. This prevents deadlock on high-concurrency bursts.
        try:
            app = (
                Application.objects
                .select_for_update(nowait=True)
                .get(id=application_id, status="applied")
                # The status filter IS the compare: if status changed, this raises DoesNotExist
            )
        except Application.DoesNotExist:
            # Either wrong ID, or status already advanced by another worker
            raise ApplicationAlreadyAdvanced(application_id)
        except OperationalError:
            # Lock contention: another transaction has this row locked
            raise ConcurrentModificationError(application_id)

        app.status = "screening"
        app.updated_at = now()
        app.save(update_fields=["status", "updated_at"])

        # Schedule Calendly invite AFTER commit, via post-save signal or
        # explicit task dispatch. Never schedule external side effects inside
        # the transaction — if the external call fails, the transaction rollback
        # undoes the status change and we lose the event.
        return app

# Caller dispatches the Celery task after the service returns:
# transaction.on_commit(lambda: send_calendly_invite.delay(app.id))
```

**Why `transaction.on_commit`**: Scheduling a Celery task inside `atomic()` is dangerous.
If the Celery broker accepts the task but the transaction rolls back, the task fires with no
corresponding DB record. `on_commit` hooks only fire after the transaction successfully commits.

### 7.2 Savepoints for IntegrityError Absorption

When processing bulk imports or multi-step operations, a single constraint violation should
not abort the entire operation. Django's `savepoint` context manager creates sub-transaction
boundaries.

```python
def bulk_import_experts(expert_data: list[dict]) -> tuple[int, list[dict]]:
    """
    Imports experts from an external list. Skips duplicates (by email)
    without aborting the full batch.
    """
    created = 0
    skipped = []

    with transaction.atomic():  # outer transaction: all-or-nothing
        for item in expert_data:
            sid = transaction.savepoint()  # sub-transaction boundary
            try:
                Expert.objects.create(**item)
                transaction.savepoint_commit(sid)
                created += 1
            except IntegrityError:
                # Email already exists. Roll back ONLY this row's savepoint.
                # The outer transaction remains healthy.
                transaction.savepoint_rollback(sid)
                skipped.append(item)

    return created, skipped
```

**Why this matters**: Without the savepoint, the first IntegrityError marks Django's
transaction as broken (in PostgreSQL, any error in a transaction aborts all subsequent
statements). The savepoint gives us a clean rollback point that restores the transaction to
a non-broken state.

### 7.3 Optimistic Locking for Scores

Score updates happen frequently from Celery workers. Rather than pessimistic locking (which
creates a queue), use optimistic locking with a `version` field. The update succeeds only if
the version has not changed since the record was read.

```python
def update_expert_score(expert_id: UUID, listing_id: UUID, new_scores: dict) -> ExpertScore:
    with transaction.atomic():
        score = ExpertScore.objects.get(expert_id=expert_id, listing_id=listing_id)
        current_version = score.version

        updated = ExpertScore.objects.filter(
            expert_id=expert_id,
            listing_id=listing_id,
            version=current_version  # This IS the compare-and-swap
        ).update(
            accuracy_score=new_scores["accuracy"],
            speed_score=new_scores["speed"],
            consistency_score=new_scores["consistency"],
            composite_score=new_scores["composite"],
            version=current_version + 1,
            updated_at=now(),
        )

        if updated == 0:
            # Another worker updated this record between our read and write.
            # Raise and let Celery retry.
            raise StaleScoreUpdate(expert_id, listing_id)

        return ExpertScore.objects.get(expert_id=expert_id, listing_id=listing_id)
```

---

## 8. Background Task Pipeline (Celery)

All Celery tasks follow three rules:
1. **Idempotent**: safe to run multiple times with the same arguments
2. **Atomic**: they either complete fully or leave the system unchanged
3. **Bounded**: they have timeouts; they never run forever

```python
# tasks/reminder_tasks.py

@shared_task(
    bind=True,
    max_retries=5,
    default_retry_delay=60,      # 1 minute
    soft_time_limit=30,          # Raise SoftTimeLimitExceeded at 30s
    time_limit=60,               # SIGKILL at 60s (hard kill)
    autoretry_for=(PostmarkTemporaryError, requests.Timeout),
    retry_backoff=True,          # Exponential backoff: 60s, 120s, 240s...
    retry_backoff_max=3600,      # Cap at 1 hour between retries
    retry_jitter=True,           # Add randomness to avoid thundering herd
)
def send_reminder(self, notification_event_id: str) -> None:
    """
    Sends a single notification. Idempotent via Postmark's idempotency key.
    """
    try:
        event = NotificationEvent.objects.select_for_update(nowait=True).get(
            id=notification_event_id,
            status="pending"
        )
    except NotificationEvent.DoesNotExist:
        # Already sent by another worker — this is fine, return silently
        return
    except OperationalError:
        # Row locked by another worker actively sending it
        raise self.retry(countdown=5)

    with transaction.atomic():
        # Mark as in-flight before sending to prevent duplicate dispatch
        event.status = "sending"
        event.save(update_fields=["status"])

    try:
        postmark_client.send_email(
            From="noreply@verita-ai.com",
            To=event.expert.user.email,
            TemplateAlias=event.event_type,
            TemplateModel=event.payload,
            MessageStream="outbound",
            # Postmark deduplicates on this key server-side
            # If we retry, Postmark discards the second send
            Headers=[{"Name": "X-PM-KeepID", "Value": event.idempotency_key}],
        )
    except PostmarkTemporaryError as exc:
        # Roll back to pending so another worker can retry
        NotificationEvent.objects.filter(id=notification_event_id).update(
            status="pending"
        )
        raise self.retry(exc=exc)

    NotificationEvent.objects.filter(id=notification_event_id).update(
        status="sent",
        sent_at=now(),
        postmark_message_id=postmark_response.message_id,
    )
```

### 8.1 Periodic Task Schedule

```python
# celery_config.py  (Celery Beat schedule)

CELERY_BEAT_SCHEDULE = {
    # Sync expert availability from Calendly
    "sync-calendly-availability": {
        "task": "tasks.integrations.sync_calendly_availability",
        "schedule": crontab(minute="*/10"),  # Every 10 minutes
    },

    # Pull Insightful productivity metrics for active experts
    "sync-insightful-metrics": {
        "task": "tasks.integrations.sync_insightful_metrics",
        "schedule": crontab(hour="*/1", minute="0"),  # Every hour
    },

    # Recompute leaderboard snapshots
    "recompute-leaderboard": {
        "task": "tasks.scoring.recompute_leaderboard",
        "schedule": crontab(minute="*/15"),  # Every 15 minutes
    },

    # Poll for no-shows: experts who accepted but didn't show up
    "no-show-refetch": {
        "task": "tasks.marketplace.refetch_no_shows",
        "schedule": crontab(minute="*/5"),  # Every 5 minutes
    },

    # Dispatch pending reminders
    "dispatch-pending-reminders": {
        "task": "tasks.reminders.dispatch_due_reminders",
        "schedule": crontab(minute="*/2"),  # Every 2 minutes
    },
}
```

### 8.2 No-Show Refetch Window

An expert accepts an interview slot via Calendly but doesn't join. We don't immediately
mark them as a no-show — the system polls within a configurable window.

```python
# tasks/marketplace.py

@shared_task
def refetch_no_shows():
    """
    Find accepted applications whose Calendly event was scheduled in the past
    but the application is still in 'interview_scheduled' status.
    Refetch from Calendly to confirm no-show before marking.
    """
    cutoff = now() - timedelta(minutes=30)  # 30-minute grace window

    candidates = Application.objects.filter(
        status="interview_scheduled",
        calendly_event_uri__isnull=False,
        updated_at__lt=cutoff,
    ).values_list("id", "calendly_event_uri")

    for app_id, event_uri in candidates:
        verify_calendly_attendance.delay(str(app_id), event_uri)
```

---

## 9. Third-Party Integration Architecture

All third-party integrations follow a consistent pattern:
1. **Thin wrapper client** in `apps/integrations/clients/` — one class per service
2. **Retry + timeout on the client** — not scattered across the codebase
3. **Circuit breaker** via Redis — stop hammering a failing service
4. **Service function in the domain app** — business logic owns the decision, not the HTTP call

### 9.1 Anthropic API — Resume Parsing

```python
# apps/integrations/clients/anthropic_client.py

class AnthropicResumeParser:
    def __init__(self):
        self.client = anthropic.Anthropic(
            api_key=settings.ANTHROPIC_API_KEY,
        )

    def parse_resume(self, resume_text: str) -> dict:
        """
        Returns structured skill vector from raw resume text.
        Called from a Celery task — never from a request/response cycle.
        """
        response = self.client.messages.create(
            model="claude-opus-4-7",
            max_tokens=1024,
            system=RESUME_PARSE_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": f"Parse this resume and extract a skill vector:\n\n{resume_text}"
            }],
        )

        raw = response.content[0].text
        try:
            skills = json.loads(raw)
            return self._validate_skill_vector(skills)
        except (json.JSONDecodeError, ValidationError):
            raise ResumeParseError("Model returned unparseable JSON")

    def _validate_skill_vector(self, skills: dict) -> dict:
        # Clamp all values to [0, 1], remove unknown skill keys
        return {
            k: max(0.0, min(1.0, float(v)))
            for k, v in skills.items()
            if k in KNOWN_SKILL_KEYS and isinstance(v, (int, float))
        }
```

```python
# tasks/accounts.py

@shared_task(
    max_retries=3,
    autoretry_for=(AnthropicAPIError, requests.Timeout),
    retry_backoff=True,
)
def parse_expert_resume(expert_id: str, s3_key: str):
    text = s3_client.download_text(s3_key)  # download from S3
    parser = AnthropicResumeParser()
    skill_vector = parser.parse_resume(text)

    Expert.objects.filter(id=expert_id).update(
        skill_vector=skill_vector,
        updated_at=now(),
    )
    # Update triggers match score recomputation for existing applications
    recompute_match_scores_for_expert.delay(expert_id)
```

### 9.2 Stripe Webhook — Idempotent Processing

Stripe retries failed webhooks. The handler must be idempotent.

```python
# apps/integrations/views.py

@csrf_exempt
def stripe_webhook(request):
    payload = request.body
    sig_header = request.META.get("HTTP_STRIPE_SIGNATURE")

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
    except (ValueError, stripe.error.SignatureVerificationError):
        return HttpResponse(status=400)

    # Idempotency check: have we processed this event ID already?
    if StripeEvent.objects.filter(stripe_event_id=event["id"]).exists():
        return HttpResponse(status=200)  # Already processed, ack to Stripe

    # Persist the raw event before processing
    StripeEvent.objects.create(stripe_event_id=event["id"], payload=event)

    # Dispatch to Celery — return 200 immediately so Stripe doesn't retry
    process_stripe_event.delay(event["id"])
    return HttpResponse(status=200)
```

### 9.3 Calendly — Scheduling Integration

```python
# apps/integrations/clients/calendly_client.py

class CalendlyClient:
    BASE_URL = "https://api.calendly.com"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {settings.CALENDLY_API_KEY}",
            "Content-Type": "application/json",
        })
        # Retry on 429 (rate limit) and 5xx server errors
        retry_strategy = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            respect_retry_after_header=True,  # honor Calendly's Retry-After
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry_strategy))

    def get_event(self, event_uri: str) -> dict:
        response = self.session.get(
            f"{self.BASE_URL}/scheduled_events/{event_uri}",
            timeout=(3.05, 10),  # (connect, read) timeouts
        )
        response.raise_for_status()
        return response.json()["resource"]
```

---

## 10. Caching Strategy

The rule: cache reads that are expensive AND tolerate staleness. Never cache writes.

```
Layer 1 — Django request cache (in-memory, per-request)
  • Expert permission check results (don't hit DB twice per request)

Layer 2 — Redis (ElastiCache, TTL-based)
  • Listing detail pages: TTL 60s (listings don't change per-second)
  • Expert public profiles: TTL 300s
  • Leaderboard: TTL 900s (15 min — refreshed by Celery beat)

Layer 3 — PostgreSQL read replica
  • All admin dashboard queries
  • Analytics and reporting queries
  • Leaderboard computation (heavy GROUP BY + RANK)

No cache:
  • Application status (must be fresh — status drives business logic)
  • Payment records (always hit primary)
  • Expert's own profile page (they'll see stale data after updating)
```

```python
# apps/marketplace/services/listing_service.py

def get_listing_detail(listing_id: UUID) -> dict:
    cache_key = f"listing:detail:{listing_id}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    listing = Listing.objects.select_related("client").get(id=listing_id)
    data = ListingDetailSerializer(listing).data

    cache.set(cache_key, data, timeout=60)
    return data


def invalidate_listing_cache(listing_id: UUID) -> None:
    cache.delete(f"listing:detail:{listing_id}")
    # Called from post_save signal when listing is updated
```

---

## 11. Scoring and Gamification System

### 11.1 Score Computation

Scores are computed by a Celery task triggered on task completion events from the client
(AI lab). The composite score is a weighted average designed to reward quality over raw speed.

```python
# apps/scoring/services.py

SCORE_WEIGHTS = {
    "accuracy": Decimal("0.60"),      # quality of output is primary signal
    "speed": Decimal("0.25"),         # throughput matters but not at expense of quality
    "consistency": Decimal("0.15"),   # sustained quality over time
}

def compute_composite_score(scores: dict) -> Decimal:
    return sum(
        Decimal(str(scores[dim])) * weight
        for dim, weight in SCORE_WEIGHTS.items()
    )
```

### 11.2 Tier Promotion

Expert tier (standard → verified → elite) is derived from composite scores over a rolling
window. Promotion is a Celery task that runs daily.

```python
# tasks/scoring.py

@shared_task
def evaluate_tier_promotions():
    """
    Promotes or demotes experts based on 30-day rolling composite score.
    Tier changes trigger notification events.
    """
    active_experts = Expert.objects.filter(status="active").iterator(chunk_size=500)

    for expert in active_experts:
        thirty_day_avg = (
            ExpertScore.objects
            .filter(expert_id=expert.id, updated_at__gte=now() - timedelta(days=30))
            .aggregate(avg=Avg("composite_score"))["avg"]
        )

        if thirty_day_avg is None:
            continue

        new_tier = _score_to_tier(thirty_day_avg)

        if new_tier != expert.tier:
            with transaction.atomic():
                Expert.objects.filter(id=expert.id).update(tier=new_tier)
                # Emit notification event — expert gets an email
                NotificationEvent.objects.create(
                    expert_id=expert.id,
                    event_type="tier.changed",
                    payload={"old_tier": expert.tier, "new_tier": new_tier},
                    channel="email",
                    idempotency_key=f"tier-change-{expert.id}-{now().date()}",
                )

def _score_to_tier(score: Decimal) -> str:
    if score >= Decimal("0.90"):
        return "elite"
    elif score >= Decimal("0.75"):
        return "verified"
    return "standard"
```

---

## 12. Security Design

### 12.1 Authentication

JWTs with short-lived access tokens (15 min) and longer-lived refresh tokens (7 days) stored
in HTTP-only cookies. Never in localStorage — XSS can read localStorage; HTTP-only cookies
cannot be accessed by JavaScript.

```python
# settings/security.py
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,       # Issue new refresh on each use
    "BLACKLIST_AFTER_ROTATION": True,    # Invalidate old refresh tokens
    "ALGORITHM": "RS256",                # Asymmetric: verify without the private key
    "SIGNING_KEY": private_key,          # From AWS Secrets Manager at startup
    "VERIFYING_KEY": public_key,
}
```

### 12.2 PII Handling

Expert PII (name, email, resume content) must be protected at rest and in transit.

- Resume text extracted from PDFs is **never stored in PostgreSQL**. Raw file in S3
  (server-side encrypted). Only the parsed `skill_vector` JSONB lives in the DB.
- Stripe handles all card data — we never touch raw card numbers.
- Expert emails are in `auth_user.email`. Queries that don't need email don't join `auth_user`.
- Admin endpoints that expose PII require `IsOps` permission + request logging.

### 12.3 Stripe Webhook Signature Verification

Already shown above. The signature check happens before any DB work. If the signature fails,
return 400 immediately — no log spam, no DB hit.

---

## 13. Observability

Logging, metrics, and tracing are not afterthoughts. At a marketplace, silent failures
(notification not sent, score not updated, application stuck) are business failures.

```python
# Every Celery task emits structured logs
import structlog
logger = structlog.get_logger()

@shared_task
def send_reminder(self, notification_event_id: str):
    log = logger.bind(
        task="send_reminder",
        notification_event_id=notification_event_id,
        attempt=self.request.retries + 1,
    )
    log.info("task.started")
    try:
        # ... task body
        log.info("task.completed")
    except Exception as exc:
        log.error("task.failed", error=str(exc), exc_info=True)
        raise
```

**Key metrics to instrument (CloudWatch custom metrics):**

| Metric | Alert threshold |
|---|---|
| `notification.send_latency_p99` | > 30s → PagerDuty |
| `celery.task_queue_depth` | > 500 → alert |
| `matching.score_p50` | Drift > 15% week-over-week → alert |
| `application.no_show_rate` | > 20% → alert (indicates bad matching) |
| `stripe.webhook_failure_rate` | > 0% → immediate alert |
| `db.query_p99` | > 500ms → alert |

---

## 14. Database Migration Strategy

Migrations in production carry real risk. The rules:

1. **Additive first**: New columns default to `NULL` or have a safe default. Never add a
   `NOT NULL` column without a default in a single migration — PostgreSQL holds an
   `ACCESS EXCLUSIVE` lock for the full table rewrite.

2. **Deploy-then-backfill pattern**:
   - Migration 1: Add nullable column (fast, no lock)
   - Deploy code that writes to new column
   - Migration 2: Backfill via `UPDATE ... WHERE column IS NULL LIMIT 10000` in batches
   - Migration 3: Add `NOT NULL` constraint after backfill completes

3. **Index creation**: Always `CREATE INDEX CONCURRENTLY`. Non-concurrent index creation
   blocks writes on the entire table.

4. **Merge migrations**: On a fast-moving team with parallel branches, migration conflicts
   are common. The discipline is: `python manage.py makemigrations --merge` + review that
   the merged migration respects dependency order (no forward FK references without the
   referenced table existing).

```python
# Example: safe NOT NULL addition via multi-step

# Step 1 (deployed first):
class Migration(migrations.Migration):
    operations = [
        migrations.AddField(
            model_name="expert",
            name="tier",
            field=models.CharField(max_length=20, null=True),
            # null=True so existing rows don't need a value yet
        ),
    ]

# Step 2 (data migration — runs after code is deployed and writes are populating the field):
class Migration(migrations.Migration):
    operations = [
        migrations.RunPython(
            code=lambda apps, schema: apps.get_model("accounts", "Expert")
                .objects.filter(tier__isnull=True)
                .update(tier="standard"),
            reverse_code=migrations.RunPython.noop,
        )
    ]

# Step 3 (after backfill confirmed complete):
class Migration(migrations.Migration):
    operations = [
        migrations.AlterField(
            model_name="expert",
            name="tier",
            field=models.CharField(max_length=20, null=False, default="standard"),
        )
    ]
```

---

## 15. Scalability Path

The platform is intentionally a monolith today. Here is the extraction map when specific
bottlenecks justify it:

| Bottleneck | Current approach | Extraction path |
|---|---|---|
| Matching engine CPU | Python scoring in-process | Extract as a dedicated Matching Service with pgvector or Pinecone; feed via async events |
| Notification volume | Celery + Postmark | Extract as a Notification Service with its own queue; keep core platform unaware of delivery details |
| Score computation | Celery tasks | Extract as a Scoring Service consumed by ML pipeline; decouple from Django ORM |
| Read query load | Single read replica | Add read replicas per domain; partition Postgres by tenant (client) |
| Task queue contention | Single Redis cluster | Separate brokers per queue priority (high/normal/low) |

**Database sharding is not on the horizon.** A well-indexed PostgreSQL with read replicas
handles tens of millions of rows comfortably. The matching + leaderboard queries are the
expensive ones, and both are solved by read replicas + caching before sharding becomes relevant.

---

## 16. Key Engineering Decisions — Summary

| Decision | Why |
|---|---|
| Django monolith over microservices | Team size and seed stage. Service coordination overhead kills velocity before you need it. Clean app boundaries inside the monolith enable future extraction. |
| PostgreSQL over MongoDB(SQL vs NoSQL) | Marketplace data is relational. Transactions, foreign keys, and ACID guarantees are load-bearing. JSONB gives us the flexibility of document storage where we need it (skill vectors, notification payloads) without sacrificing joins. |
| Cursor pagination over page-number | Marketplace listings are written constantly. Page-number pagination produces duplicates and skips under concurrent writes. Cursor pagination is stable. |
| `select_for_update(nowait=True)` over pessimistic queue | `nowait` fails fast under contention rather than queuing. Celery retries handle the failure gracefully. Queueing at the DB level is invisible and can cause cascading slowness. |
| Leaderboard as materialized snapshot | Real-time `RANK()` on every request is a table scan. 15-minute staleness is acceptable for a leaderboard. |
| `transaction.on_commit` for external side effects | External calls (Celery tasks, Calendly, Postmark) inside a transaction that rolls back leave the external system in an inconsistent state. `on_commit` guarantees the DB write committed before the side effect fires. |
| Separate `idempotency_key` on notifications | Postmark deduplication + our own status guard prevents duplicate emails under Celery retry storms. |
| Anthropic API called from Celery only | LLM calls are slow (2-10s). Blocking a request/response thread on them would exhaust the web worker pool. Async via Celery decouples user experience from ML latency. |
| AWS Elastic Beanstalk over ECS/K8s | Zero dedicated DevOps at seed. EB provides auto-scaling, rolling deploys, and CloudWatch integration with a single config file. |

---
