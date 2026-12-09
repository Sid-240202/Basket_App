# Basketly — Supermarket Basket Analytics

A responsive basket analytics application with a FastAPI backend, browser
dashboard and Supabase PostgreSQL database.

## Project structure

| Path | What's inside |
| --- | --- |
| [`main.py`](main.py) | FastAPI entry point |
| [`basket_app/`](basket_app/) | API, authentication, database models, CSV processing and recommendations |
| [`frontend/`](frontend/) | Dashboard HTML, CSS, and JavaScript |
| [`migrations/`](migrations/) | Alembic PostgreSQL schema migrations |
| [`tests/`](tests/) | Unit and database integration tests |
| [`data/`](data/) | Source dataset and analysis outputs |
| [`docs/architecture.svg`](docs/architecture.svg) | Application architecture |
| [`validate_recommendations.py`](validate_recommendations.py) | Reproducible recommendation evaluation |
| [`export_cleaned_data.py`](export_cleaned_data.py) | Clean and export the source dataset |

## Run locally

Use Python 3.10 or later and a Supabase PostgreSQL database.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set SUPABASE_DB_URL and PAI_SECRET_KEY in .env before the next two commands.
alembic upgrade head
uvicorn main:app --reload
```

Open `http://127.0.0.1:8000`. Create an account and sign in. The API docs are
available at `http://127.0.0.1:8000/docs`. New and existing accounts start with
analyst access when the role migration is applied. Sign-in uses the application's
own account table and tokens.

### Accounts and workspace access

For initial administrator setup after `alembic upgrade head`, an operator with
access to the backend database can promote a registered account from the project
directory.

```bash
python -m basket_app.admin_setup YOUR_USERNAME
```

Sign in again to receive the new role. Use the database owner or a server role
with appropriate permissions for the FastAPI database connection. Migration
`0002_account_roles` enables row-level security on the project tables without
adding policies for browser clients. Use the FastAPI routes from the dashboard.

| Feature | Analyst | Administrator |
| --- | --- | --- |
| Overview, item ranking, filtered records, co-purchases, CSV export | Yes | Yes |
| Personal profile, password change and User guide | Yes | Yes |
| Upload, view, replace, export or remove your own private CSV | Yes | Yes |
| Create team task lists and collaborate by invitation | Yes | Yes |
| Shared dataset import and basket edits | | Yes |
| Account search, analyst blocking, role changes, session revocation and audit history | | Yes |
| Review team task lists and post feedback | | Yes |

Administrators can load the supplied CSV with **Load sample dataset** or
**Refresh dataset**. Re-import replaces the shared basket data. In **Admin
accounts**, record a reason when moderating an analyst. Blocking and revoking
sessions invalidate existing tokens. Unblocking lets the analyst sign in again
with their current password. Administrator accounts are protected from these
in-app blocking actions. Administrators can grant admin access to active analysts
or remove it from another administrator. The app prevents self-demotion. Role
changes require a reason, appear in the audit history and invalidate the target's
existing sessions. A JWT identifies the account and session version. Protected
requests check the current role in PostgreSQL.
The account overview shows active and blocked analysts and moderation activity
over the last seven days. Filter the audit log by account ID and action. It also
records rejected sign-ins for known accounts and shared basket item deletions.

In **Settings**, changing your own password requires the current password and
signs you out on all devices. Use **User guide** for analytics instructions and
guidance on interpreting basket counts and co-purchases, role permissions and account privacy.

### Upload a private dataset

In **My dataset**, upload a UTF-8 CSV of at most 2 MiB with `Member_number`,
`Date` in `DD-MM-YYYY`, and `itemDescription`. The app cleans the rows and shows
the counts, top items and a preview. Upload again to replace your dataset or use
**Remove dataset** to delete it. **Export cleaned CSV** downloads all cleaned
rows. The shared dashboard continues to use the coursework dataset. The API
derives ownership from the authenticated account, including for administrators.

Migration `0003_private_datasets` creates the private dataset table with row-level
security and expands the audit log. Apply `alembic upgrade head` before starting
the updated app. Existing accounts, baskets and audit events carry over.

### Coordinate work with Team tasks

Create a named list, such as **Basket data review**, and invite an active account
by its exact username. Grant **Viewer** for read access or **Editor** for task
creation, editing, deletion and commenting. The list owner can change
permissions or remove access. Removing a member clears their assignments and
retains their authored tasks and comments.

Assign a task to an active list member, then use **Assigned to me** or
**Created by me** to filter the list. Open **Comments** to read the activity
thread. Type `@username` to mention an active list member in a comment. Mentions
appear in the thread. Administrators can review all lists and add feedback
under the **Admin reviewer** role. List permissions apply in the API service
and in the browser.

Migration `0004_shared_tasks` adds the list, membership, task and comment
tables with row-level security. Apply `alembic upgrade head` to an existing
database before starting the updated app. Team tasks use their own tables
in the same Supabase database.

### Configuration and secrets

| Variable | Use |
| --- | --- |
| `SUPABASE_DB_URL` | PostgreSQL connection URI from **Connect** in the Supabase dashboard. Use a session-mode pooler URI if direct connectivity is unavailable. |
| `PAI_SECRET_KEY` | JWT signing secret of at least 32 characters. Generate one with `openssl rand -hex 32`. |
| `SUPABASE_TEST_DB_URL` | Optional disposable PostgreSQL endpoint for integration tests. |
| `ALLOW_REGISTRATION` | Defaults to `true`. Set `false` and restart the app to close account creation while retaining sign-in for existing users. |

Store real values in the ignored `.env` or in your deployment's secret store.
The checked-in `.env.example` contains blank settings. The application uses
the database connection URI directly and requires no service-role API key.
To enter the database password without echoing it, save the dashboard URI with
its placeholder intact and run `python -m basket_app.env_setup`. It encodes
the password and writes `.env` with owner-only permissions.

## Features

- Account registration, salted Argon2id password hashing, 12-character minimum
  passwords, generic login errors, and short-lived JWT sessions.
- CSV import, cleaning and duplicate-row quantity preservation.
- Top/bottom item rankings, per-member item/basket totals, daily/monthly basket trends,
  basket sizes and co-occurrence rankings through the analytics API.
- Overview charts for popular items, monthly baskets and basket sizes.
- Member, item, date and minimum-basket-size filters with CSV export.
- Co-purchase pair rankings and item recommendations.
- Basket item create, update and delete operations.
- Parameterised database queries and allowlisted read-only SQL examples.

All signed-in users share the coursework dataset. The source does not include
prices, revenue, store, demographic, payment or receipt-ID information, so the
application does not infer those measures or distinguish multiple same-day
visits by a member.

## Testing and evaluation

```bash
python -m unittest discover -s tests -v
python validate_recommendations.py
python validate_recommendations.py --folds 5
```

The database-free tests cover CSV validation, configuration, password security
and frontend assets. Integration tests cover authentication, HTTP error
responses, PostgreSQL CRUD, filtering, parameter binding, recommendations and
Alembic migrations. Integration tests recreate the application tables. Set
`SUPABASE_TEST_DB_URL` only to a disposable local PostgreSQL database or a
separate Supabase test project. The integration tests are skipped if it is unset.

Collaboration tests cover invitation, role changes and removal, assignment
filters, comments, mentions, administrator review and isolation between lists.
The 10-fold evaluation groups baskets by member and rebuilds the graph and
popularity baseline for each training split. The baseline led in all ten folds.
Mean Hit@5 was **35.80% for the graph** and **37.52% for the baseline**.
Run the evaluation commands above to regenerate the fold-level CSV outputs in
`data/`.

## Data tools

Regenerate the cleaned dataset from the source CSV:

```bash
python export_cleaned_data.py
```

The cleaned export contains one row per member, date and item, with a `quantity`
column for repeated source rows. The browser's Explore page exports the current
filtered database rows.
