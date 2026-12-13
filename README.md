# Basketly — Supermarket Basket Analytics

Basketly implements the WM9QF-15 Supermarket Basket Data Management and AI-Ready Analytics System with FastAPI, a browser dashboard and Supabase PostgreSQL.

## Repository map

This map follows the same areas as Appendix D of the reflective report.

| Area | Files and purpose |
| --- | --- |
| Setup and startup | [`main.py`](main.py) exposes the app in [`basket_app/main.py`](basket_app/main.py). [`requirements.txt`](requirements.txt) lists runtime and test dependencies. [`.env.example`](.env.example) is the configuration template. |
| Dashboard | [`frontend/index.html`](frontend/index.html) and [`frontend/static/`](frontend/static/) contain the dashboard HTML, CSS and JavaScript. |
| API and accounts | [`basket_app/api.py`](basket_app/api.py) serves basket data and analytics. [`auth.py`](basket_app/auth.py), [`schemas.py`](basket_app/schemas.py), [`security.py`](basket_app/security.py), [`admin_setup.py`](basket_app/admin_setup.py) and [`personal_data.py`](basket_app/personal_data.py) cover account operations, validation, tokens and private uploads. |
| Team tasks | [`basket_app/tasks.py`](basket_app/tasks.py), [`basket_app/task_service.py`](basket_app/task_service.py) and [`frontend/static/tasks.js`](frontend/static/tasks.js) implement lists, permissions, assignments and comments. |
| Database | [`basket_app/database.py`](basket_app/database.py), [`models.py`](basket_app/models.py) and [`repositories.py`](basket_app/repositories.py) manage sessions, tables and queries. [`alembic.ini`](alembic.ini) and [`migrations/versions/`](migrations/versions/) configure revisions 0001 to 0005. |
| Cleaning and ranking | [`basket_app/pipeline.py`](basket_app/pipeline.py), [`basket_app/analytics.py`](basket_app/analytics.py) and [`export_cleaned_data.py`](export_cleaned_data.py) clean basket lines, rank co-purchases and export the results. |
| Inputs and evaluation | [`data/`](data/) contains the [supplied CSV](data/Supermarket_dataset_PAI.csv), [cleaned export](data/cleaned_basket_items.csv), [ten-fold results](data/recommendation_cross_validation.csv) and [five-fold results](data/recommendation_cross_validation_5_fold.csv). [`validate_recommendations.py`](validate_recommendations.py) reproduces the evaluation. |
| Verification | [`tests/`](tests/) contains the unit and PostgreSQL integration tests. [`screenshots/`](screenshots/) holds report figures and test evidence. [`docs/architecture.svg`](docs/architecture.svg) shows how the application components connect. |
| Report source | [`generate_report.py`](generate_report.py) builds the Word report from the tracked data and figures. |

## Run locally

From the repository root, use Python 3.10 or later and a Supabase PostgreSQL database.

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
# Set SUPABASE_DB_URL and PAI_SECRET_KEY in .env before running the migration.
alembic upgrade head
uvicorn main:app --reload
```

Open `http://127.0.0.1:8000`. Create an account and sign in. The API docs are
available at `http://127.0.0.1:8000/docs`. New and existing accounts start with
analyst access when the role migration is applied. Sign-in uses the application's
own account table and tokens. See [Configuration and secrets](#configuration-and-secrets)
for help filling in the template.

## Verify and reproduce the results

Run the test command from the repository root.

```bash
python -m unittest discover -s tests -v
```

For all 39 tests, set `SUPABASE_TEST_DB_URL` in `.env` to a disposable
PostgreSQL database that is separate from the application database.
The integration tests recreate tables in that test database. Leaving the
setting blank runs the 12 database-free tests and skips the 27 integration tests.

The commands from Appendix C.3 regenerate the cleaned CSV and evaluation outputs
in [`data/`](data/).

```bash
python export_cleaned_data.py
python validate_recommendations.py
python validate_recommendations.py --folds 5
python benchmark_graph.py
```

The cleaned export contains one row per member, date and item, with a `quantity`
column for repeated source rows. The evaluation holds each member's baskets in
the same fold and rebuilds both rankings per training split. The popularity
baseline led in all ten folds, with mean Hit@5 of **37.52%** versus **35.80%**
for the co-purchase graph. Its lead ranged from 1.05 to 2.14 percentage points.
Popularity counts training baskets containing each product. Both methods
exclude the selected product. The graph returns only observed neighbours
and leaves any remaining slots empty.

The script prints how often the graph returned fewer than five suggestions.
The CSV column `short_lists` counts those queries per fold. The column
`unseen_anchors` counts the subset whose selected product never appeared
in training. The ten-fold totals are 18 and 2 respectively.

The [dashboard](screenshots/dashboard.png) shows all 24 months of the supplied
data. For [whole milk](screenshots/relationships.png), the five leading partners
are other vegetables (222 baskets), rolls/buns (209), soda (174), yogurt (167)
and sausage (134). Other vegetables appear in 9.4% of milk baskets and 12.2%
of all baskets, giving a lift of 0.77.

The benchmark measures graph construction after grouping the source rows.
It reports seven trials at the original volume and at ten times that volume,
with the same product mix. Times vary by machine.

To regenerate the report, install its optional dependency and run the generator.

```bash
python -m pip install 'python-docx>=1.2,<2'
python generate_report.py
```

The generator writes `build/Basketly_Final.docx` with the report text, references
and appendices. It excludes the course front sheet. Export this document to PDF
after checking the page breaks. Keep only the final PDF in `submission/`.

## App workflows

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

Migration `0005_purchase_date` checks that each stored purchase date is a
valid calendar date in YYYY-MM-DD format. It validates existing rows during
the upgrade. The application stores dates in this format and accepts
DD-MM-YYYY in the source CSV.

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
