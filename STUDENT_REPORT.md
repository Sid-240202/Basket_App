# Supermarket Basket Analytics — Development Notes

The current reflective report and verified evidence are in [PAI_Basket_Analytics_Report.docx](PAI_Basket_Analytics_Report.docx).

**Student Name:** Siddharth Pal
**Course:** PAI — Practical AI / Data Engineering
**Assignment:** Individual Project — Supermarket Basket Analytics API
**Date:** December 7, 2026

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [System Architecture](#2-system-architecture)
3. [Data Pipeline & Validation](#3-data-pipeline--validation)
4. [API Design & Endpoints](#4-api-design--endpoints)
5. [Database Schema & Models](#5-database-schema--models)
6. [Authentication & Security](#6-authentication--security)
7. [Analytics & Recommendations](#7-analytics--recommendations)
8. [Testing & Validation Results](#8-testing--validation-results)
9. [Ten-Fold Recommendation Evaluation](#9-ten-fold-recommendation-evaluation)
10. [Challenges & Lessons Learned](#10-challenges--lessons-learned)
11. [Future Improvements](#11-future-improvements)
12. [Appendices](#12-appendices)

---

## 1. Project Overview

### 1.1 Problem Statement

Supermarkets generate massive volumes of transactional data daily. Extracting actionable insights — such as frequently co-purchased items, peak shopping periods, and customer purchase patterns — enables better inventory management, targeted promotions, and personalized recommendations. This project delivers a coursework **RESTful API** that ingests raw supermarket basket data, cleans and normalizes it, stores it in a relational database (PostgreSQL on Supabase), and exposes authenticated endpoints for analytics, ad-hoc querying, and item recommendations.

### 1.2 Scope & Deliverables

| Deliverable | Status | Location |
|-------------|--------|----------|
| Data cleaning pipeline (CSV → normalized CSV) | ✅ Complete | `basket_app/pipeline.py`, `export_cleaned_data.py` |
| FastAPI application with JWT authentication | ✅ Complete | `basket_app/main.py`, `basket_app/auth.py` |
| SQLAlchemy ORM models & migrations | ✅ Complete | `basket_app/models.py`, `basket_app/database.py` |
| Repository layer with optimized queries | ✅ Complete | `basket_app/repositories.py` |
| Pydantic schemas for request/response validation | ✅ Complete | `basket_app/schemas.py` |
| Co-occurrence graph for recommendations | ✅ Complete | `basket_app/analytics.py` |
| Activity logging (audit trail) | ✅ Complete | `basket_app/logging_service.py` |
| Configuration management with validation | ✅ Complete | `basket_app/config.py`, `.env.example` |
| Secure password setup utility | ✅ Complete | `basket_app/env_setup.py` |

### 1.3 Technology Stack

| Layer | Technology | Version |
|-------|------------|---------|
| Web Framework | FastAPI | 0.115+ |
| ORM | SQLAlchemy | 2.1+ |
| Database | PostgreSQL (Supabase) | 15+ |
| Driver | psycopg | 3.x |
| Validation | Pydantic | 2.14+ |
| Auth | python-jose (JWT) + pwdlib | Latest |
| Config | python-dotenv | Latest |
| Testing | pytest (implied) | — |

---

## 2. System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        CLIENT (Browser / curl)                      │
└────────────────────────────────┬────────────────────────────────────┘
                                 │ HTTPS + Bearer Token
                                 ▼
┌─────────────────────────────────────────────────────────────────────┐
│                        FASTAPI APPLICATION                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │
│  │  Auth Router │  │  API Router  │  │ Static Files │              │
│  │  (/auth)     │  │  (/api)      │  │  (/static)   │              │
│  └──────┬───────┘  └──────┬───────┘  └──────────────┘              │
│         │                 │                                         │
│         ▼                 ▼                                         │
│  ┌──────────────────────────────────────────────┐                  │
│  │           DEPENDENCY INJECTION               │                  │
│  │  get_db() → Session │ get_current_user()    │                  │
│  └────────────────────┬─────────────────────────┘                  │
│                       │                                            │
│         ┌─────────────┼─────────────┐                              │
│         ▼             ▼             ▼                              │
│  ┌──────────┐  ┌──────────┐  ┌──────────────┐                      │
│  │Pipeline  │  │Analytics │  │ Repositories │                      │
│  │(clean/   │  │(co-occur │  │ (SQLAlchemy  │                      │
│  │ export)  │  │ rence)   │  │  queries)    │                      │
│  └──────────┘  └──────────┘  └──────┬───────┘                      │
│                                     │                              │
└─────────────────────────────────────┼──────────────────────────────┘
                                      │ SQLAlchemy / psycopg
                                      ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    POSTGRESQL (SUPABASE)                            │
│  users │ members │ items │ transactions │ basket_items              │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.2 Request Flow

1. **Authentication**: Client registers/logs in via `/auth/register` or `/auth/login` → receives JWT access token (30 min TTL, HS256).
2. **Authorized Request**: Client includes `Authorization: Bearer <token>` header.
3. **Dependency Resolution**: `get_current_user` decodes token, fetches `User` from DB.
4. **Business Logic**: API route calls repository methods; repositories execute parameterized SQL via SQLAlchemy.
5. **Response**: Pydantic models serialize ORM results → JSON response.

---

## 3. Data Pipeline & Validation

### 3.1 Raw Dataset Profile

| Metric | Value |
|--------|-------|
| Source File | `data/Supermarket_dataset_PAI.csv` |
| Total Rows (including header) | 38,766 |
| Data Rows | 38,765 |
| Columns | `Member_number`, `Date`, `itemDescription` |
| Date Range | 2014-01-19 to 2015-12-12 (inferred from cleaned data) |
| Unique Members | ~4,000+ (estimated) |
| Unique Items | ~100+ (estimated) |

### 3.2 Cleaning Rules (Implemented in `DataCleaner.clean()`)

| Rule | Implementation | Rejection Criteria |
|------|----------------|-------------------|
| Required columns present | `REQUIRED_COLUMNS = ("Member_number", "Date", "itemDescription")` | Raise `ValueError` if missing |
| Member number | `int(member_value)`, must be > 0 | Reject row if empty, non-numeric, or ≤ 0 |
| Date format | `datetime.strptime(date_value, "%d-%m-%Y")` → ISO `YYYY-MM-DD` | Reject row if unparseable |
| Item description | Normalize whitespace, `casefold()` for case-insensitive matching | Reject row if empty after strip |
| Deduplication | `Counter[(member_number, purchase_date, item_name)]` → `quantity` | Consolidate repeats; track `repeated_rows` |

### 3.3 Pipeline Output Statistics

| Metric | Value | Source |
|--------|-------|--------|
| Source rows processed | 38,765 | `activity.log` (×3 runs) |
| Rows rejected | 0 | `activity.log` (×3 runs) |
| Repeated rows consolidated | 759 | `activity.log` (×3 runs) |
| Cleaned basket lines exported | 38,006 | `cleaned_basket_items.csv` lines - 1 header |
| Unique (member, date, item) tuples | 38,006 | Derived from export |

**Validation**: The math checks out: `38,765 source - 0 rejected - 759 repeated = 38,006 unique cleaned lines`. The `repeated_rows` count represents the *extra* occurrences beyond the first (i.e., `sum(quantity - 1)`).

### 3.4 Cleaned Data Sample

```csv
member_number,purchase_date,item_name,quantity
1000,2014-06-24,pastry,1
1000,2014-06-24,salty snack,1
1000,2014-06-24,whole milk,1
1003,2014-02-27,rolls/buns,2   ← quantity > 1 demonstrates consolidation
```

---

## 4. API Design & Endpoints

### 4.1 Authentication Endpoints (`/auth`)

| Method | Path | Description | Request Body | Response |
|--------|------|-------------|--------------|----------|
| POST | `/auth/register` | Create new user | `UserCreate` (username, email, password≥12) | `UserResponse` (201) |
| POST | `/auth/login` | Obtain access token | OAuth2 form (username, password) | `TokenResponse` (access_token, expires_in=1800) |
| GET | `/auth/me` | Current user profile | — | `UserResponse` |

**Security Notes**: Passwords hashed via `pwdlib.PasswordHash.recommended()` (Argon2id). Tokens signed with HS256 using `PAI_SECRET_KEY` (≥32 chars). Timing-safe verification for unknown accounts prevents user enumeration.

### 4.2 Basket Analytics Endpoints (`/api`)

All endpoints require `Authorization: Bearer <token>`.

#### Dataset Management

| Method | Path | Description | Response |
|--------|------|-------------|----------|
| POST | `/api/import` | Load & clean default CSV, replace DB contents | `ImportResponse` (source_rows, imported_rows, rejected_rows, repeated_rows, summary) |

#### Summary & Metadata

| Method | Path | Description | Response |
|--------|------|-------------|----------|
| GET | `/api/summary` | Aggregate counts | `SummaryResponse` (records, members, items, baskets) |
| GET | `/api/items` | Distinct item names | `list[str]` |
| GET | `/api/members` | Distinct member numbers | `list[int]` |

#### Record Querying

| Method | Path | Key Parameters | Response |
|--------|------|----------------|----------|
| GET | `/api/records` | `member_number`, `item_name`, `start_date`, `end_date`, `min_basket_size`, `limit` (≤50k), `offset` | `list[BasketRecordResponse]` |

#### Analytics Endpoints

| Method | Path | Description | Response |
|--------|------|-------------|----------|
| GET | `/api/analytics/top-items` | Top N items by total quantity | `list[{item_name, purchases}]` |
| GET | `/api/analytics/active-members` | Top N members by purchase volume | `list[{member_number, baskets, purchases}]` |
| GET | `/api/analytics/monthly-activity` | Basket count per month (YYYY-MM) | `list[{month, baskets}]` |
| GET | `/api/analytics/daily-activity` | Basket count per day | `list[{date, baskets}]` |
| GET | `/api/analytics/basket-sizes` | Distribution of basket sizes | `list[{basket_size, basket_count}]` |
| GET | `/api/analytics/common-pairs` | Top N item pairs co-occurring in baskets | `list[{item_a, item_b, baskets_together}]` |
| GET | `/api/analytics/recommendations` | Items frequently bought with `item_name` | `list[{item_name, baskets_together}]` |

#### SQL Examples (Read-Only)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/queries/{query_name}` | Execute predefined SQL: `popular-items`, `monthly-baskets`, `active-members` |

#### Purchase CRUD

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/purchases` | Add purchase (`PurchaseCreate`) |
| PATCH | `/api/purchases/{transaction_id}/{item_id}` | Update quantity (`PurchaseUpdate`) |
| DELETE | `/api/purchases/{transaction_id}/{item_id}` | Delete line item (cascades empty transaction) |

### 4.3 Health & Static

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | `{ "status": "ok" }` |
| GET | `/` | Serves `frontend/index.html` (dashboard) |

---

## 5. Database Schema & Models

### 5.1 Entity-Relationship Diagram

```
┌─────────────┐       ┌──────────────────────┐       ┌─────────────┐
│   users     │       │    transactions      │       │    items    │
├─────────────┤       ├──────────────────────┤       ├─────────────┤
│ id (PK)     │       │ transaction_id (PK)  │       │ item_id (PK)│
│ username    │       │ member_number (FK)   │       │ item_name   │
│ email       │       │ purchase_date (TEXT) │       └──────┬──────┘
│ password_hash│      └───────────┬──────────┘              │
│ is_active   │                  │                         │
│ created_at  │                  │                         │
└─────────────┘                  │                         │
                                 │                         │
                    ┌────────────┴────────────┐            │
                    │    basket_items         │            │
                    ├─────────────────────────┤            │
                    │ transaction_id (PK,FK)  │            │
                    │ item_id (PK,FK)         │◀───────────┘
                    │ quantity (CHECK > 0)    │
                    └─────────────────────────┘
                                 ▲
                                 │
                    ┌────────────┴────────────┐
                    │      members            │
                    ├─────────────────────────┤
                    │ member_number (PK)      │
                    └─────────────────────────┘
```

### 5.2 Table Definitions (SQLAlchemy Models)

| Model | Table | Key Constraints |
|-------|-------|-----------------|
| `User` | `users` | `PK=id`, `UQ(username)`, `UQ(email)`, `is_active DEFAULT TRUE` |
| `Member` | `members` | `PK=member_number` |
| `Item` | `items` | `PK=item_id`, `UQ(item_name)` |
| `BasketTransaction` | `transactions` | `PK=transaction_id`, `FK(member_number)`, `UQ(member_number, purchase_date)`, indexes on member & date |
| `BasketItem` | `basket_items` | `PK=(transaction_id, item_id)`, `FK(transaction_id) ON DELETE CASCADE`, `FK(item_id)`, `CHECK(quantity > 0)`, index on item_id |

### 5.3 Design Decisions

- **Date stored as TEXT (ISO format)**: Simplifies monthly grouping via `substr(purchase_date, 1, 7)` and avoids timezone ambiguity.
- **Composite PK on basket_items**: Enforces one row per (transaction, item) with quantity aggregation.
- **Cascading delete**: Removing a transaction deletes its line items; if a transaction becomes empty, the API deletes it explicitly.
- **Indexes**: On `transactions.member_number`, `transactions.purchase_date`, `basket_items.item_id` for common query patterns.

---

## 6. Authentication & Security

### 6.1 Threat Model & Mitigations

| Threat | Mitigation |
|--------|------------|
| Password leakage | Argon2id hashing via `pwdlib` (memory-hard, configurable) |
| Token forgery | HS256 with secret ≥32 chars; `PAI_SECRET_KEY` validated at startup |
| Token replay | Short TTL (30 min); `iat`/`exp` claims validated |
| User enumeration | `verify_unknown_account_password` hashes dummy password for constant-time response |
| SQL injection | Bound parameters in SQLAlchemy ORM expressions. SQL examples use a fixed allowlist. |
| Credential stuffing | Rate limiting recommended at reverse proxy (nginx/Traefik) |
| Secret exposure | `.env` chmod 600 via `env_setup.py`; `.env.example` committed, `.env` gitignored |

### 6.2 Token Payload

```json
{
  "sub": "42",
  "iat": 1733600000,
  "exp": 1733601800
}
```

### 6.3 Configuration Validation (Startup)

`config.py` enforces:
- `SUPABASE_DB_URL` set, uses `postgresql+psycopg://` driver, no placeholder password
- `PAI_SECRET_KEY` ≥ 32 characters
- Raises `RuntimeError` with actionable messages if invalid

---

## 7. Analytics & Recommendations

### 7.1 Co-occurrence Graph (`ItemCooccurrenceGraph`)

**Algorithm**: Undirected weighted graph where nodes = items, edge weight = number of baskets containing both items.

```python
for basket in baskets:
    items = sorted({item.strip().casefold() for item in basket if item.strip()})
    for left, right in combinations(items, 2):
        adjacency[left][right] += 1
        adjacency[right][left] += 1
```

**Complexity**: O(B × I²) where B = baskets, I = avg items per basket. Acceptable for ~38k baskets.

### 7.2 Recommendation Endpoint

`GET /api/analytics/recommendations?item_name=whole%20milk&limit=5`

Returns top-N neighbours by `baskets_together` (descending), tie-broken alphabetically.

### 7.3 Common Pairs (SQL)

Uses self-join on `basket_items` with `right.item_id > left.item_id` to avoid duplicates, joined to `items` for names. Ordered by `baskets_together DESC`.

---

## 8. Testing & Validation Results

The 9 December verification recorded 12 passing local tests and 12 passing integration tests against isolated PostgreSQL 17.11. The integration evidence includes controlled HTTP errors, a bound item-name value and an unlisted query returning 404. See Figures A6–A9 in the Word report.

---

## 9. Ten-Fold Recommendation Evaluation

`python validate_recommendations.py` groups baskets by member and evaluates both the item co-occurrence graph and a popularity baseline on ten held-out folds. The mean Hit@5 was **35.80%** for the graph and **37.52%** for popularity. The script writes [the fold counts and results](data/recommendation_cross_validation.csv). The Word report explains the method and limitations.

---

## 10. Challenges & Lessons Learned

### 10.1 Technical Challenges

| Challenge | Resolution |
|-----------|------------|
| **Supabase connection string format** | The `postgres://` URI from Supabase must be converted to `postgresql+psycopg://` for SQLAlchemy 2.0. Handled in `config.py:25-28`. |
| **Password placeholder in URI** | Supabase provides URI with `[YOUR-DATABASE-PASSWORD]`. Built `env_setup.py` to securely prompt and inject the real password without echoing to terminal or history. |
| **Date storage & grouping** | Chose TEXT ISO format (`YYYY-MM-DD`) over DATE type to simplify `substr(purchase_date, 1, 7)` for monthly grouping and avoid driver-specific date parsing. |
| **Deduplication logic** | Raw data has multiple identical (member, date, item) rows. Used `Counter` with composite key → `quantity` field. Verified: 759 repeated rows → 38,006 unique cleaned lines. |
| **JWT secret validation** | Enforced minimum 32 chars at startup (`config.py:33-38`) to prevent weak secrets. |
| **Timing attacks on login** | Implemented `verify_unknown_account_password` hashing a dummy password so invalid usernames take same time as valid ones. |

### 10.2 Lessons Learned

1. **Configuration as code**: Validating environment at startup (not lazily) catches misconfiguration early.
2. **Explicit deduplication**: Silent data loss is dangerous; logging `rejected_rows` and `repeated_rows` makes pipeline behavior auditable.
3. **Repository pattern**: Isolating SQL in `repositories.py` keeps API handlers thin and testable.
4. **Pydantic v2 `ConfigDict`**: Modern syntax (`model_config = ConfigDict(from_attributes=True)`) replaces legacy `class Config`.
5. **Security hygiene**: `env_setup.py` with `getpass` and `chmod 600` prevents accidental secret commits.

---

## 11. Future Improvements

| Area | Proposal |
|------|----------|
| **Performance** | Add materialized views for `monthly_activity`, `basket_sizes`; paginate with keyset (cursor) instead of offset. |
| **Analytics** | Implement Apriori/FP-Growth for association rules (support, confidence, lift); add `/analytics/rules` endpoint. |
| **Authentication** | Refresh tokens; role-based access (admin vs analyst); OAuth2/OIDC integration with Supabase Auth. |
| **Testing** | Pytest suite with Testcontainers (PostgreSQL); property-based tests for pipeline; contract tests for API. |
| **Observability** | Structured JSON logging; OpenTelemetry traces; Prometheus metrics (`/metrics`). |
| **Deployment** | Dockerfile + docker-compose; GitHub Actions CI/CD; Supabase migrations via `alembic`. |
| **Frontend** | Replace static `index.html` with React/Vue dashboard using `/api` endpoints. |

---

## 12. Appendices

### Appendix A: File Inventory (Project Root)

```
PAI_Individual_Assignment/
├── main.py                     # App entry point (3 lines)
├── export_cleaned_data.py      # CLI to run pipeline (25 lines)
├── .env.example                # Template for secrets (8 lines)
├── data/
│   ├── Supermarket_dataset_PAI.csv   # Raw data (38,766 lines)
│   ├── cleaned_basket_items.csv      # Cleaned export (38,007 lines)
│   └── activity.log                  # Audit log (3 lines)
├── basket_app/
│   ├── __init__.py             # Package marker
│   ├── main.py                 # FastAPI app factory (32 lines)
│   ├── config.py               # Env validation (40 lines)
│   ├── database.py             # SQLAlchemy engine/session (23 lines)
│   ├── models.py               # ORM models (77 lines)
│   ├── schemas.py              # Pydantic models (80 lines)
│   ├── security.py             # Password/JWT utils (47 lines)
│   ├── auth.py                 # Auth routes (107 lines)
│   ├── api.py                  # Analytics API routes (219 lines)
│   ├── repositories.py         # DB queries (349 lines)
│   ├── pipeline.py             # Data cleaning (89 lines)
│   ├── analytics.py            # Co-occurrence graph (23 lines)
│   ├── logging_service.py      # Activity logger (17 lines)
│   └── env_setup.py            # Secure .env writer (56 lines)
└── .venv/                      # Virtual environment (excluded from repo)
```

### Appendix B: Key Commands

```bash
# Setup
cp .env.example .env
# Edit .env with SUPABASE_DB_URL (from Supabase Connect > Direct)
python -m basket_app.env_setup   # Prompts for password, writes .env securely

# Run pipeline manually
python export_cleaned_data.py

# Start API server
uvicorn main:app --reload --port 8000

# Test health
curl http://127.0.0.1:8000/health

# Register & login
curl -X POST http://127.0.0.1:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"alice","email":"alice@example.com","password":"supersecret123"}'

curl -X POST http://127.0.0.1:8000/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=alice&password=supersecret123"

# Import dataset (requires token)
TOKEN=<access_token_from_login>
curl -X POST http://127.0.0.1:8000/api/import \
  -H "Authorization: Bearer $TOKEN"

# Get recommendations
curl "http://127.0.0.1:8000/api/analytics/recommendations?item_name=whole%20milk&limit=5" \
  -H "Authorization: Bearer $TOKEN"
```

### Appendix C: Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SUPABASE_DB_URL` | Yes | PostgreSQL URI from Supabase (Direct connection). Format: `postgresql://postgres:PASSWORD@db.REF.supabase.co:5432/postgres` |
| `PAI_SECRET_KEY` | Yes | JWT signing secret. Generate: `openssl rand -hex 32` |
| `PAI_API_URL` | No | Base URL for frontend (default: `http://127.0.0.1:8000`) |
| `SUPABASE_URL` | No | Supabase project URL (for client SDKs) |
| `SUPABASE_PUBLISHABLE_KEY` | No | Supabase anon key (for client SDKs) |

---

## Closing Statement

The project brings together CSV cleaning, a relational data model, browser-based analysis and co-occurrence recommendations. The Word report contains the current results, limitations and AI-use disclosure.
