import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev

from docx import Document as create_document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.document import Document as DocumentType
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from basket_app.analytics import ItemCooccurrenceGraph
from basket_app.pipeline import DataCleaner, DataLoader
from validate_recommendations import FOLDS, SEED, evaluate


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_CSV = PROJECT_ROOT / "data" / "Supermarket_dataset_PAI.csv"
OUTPUT_PATH = PROJECT_ROOT / "PAI_Basket_Analytics_Report.docx"
GITHUB_REPOSITORY_URL = "https://github.com/Sid-240202/Basket_App"
BLUE = RGBColor(31, 78, 121)
MAX_MAIN_WORDS = 2800


def add_paragraph(document: DocumentType, text: str, main_text: list[str]) -> None:
    document.add_paragraph(text)
    main_text.append(text)


def add_table(
    document: DocumentType, headers: list[str], rows: list[list[str]], main_text: list[str]
) -> None:
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Light Shading Accent 1"
    for cell, text in zip(table.rows[0].cells, headers):
        cell.text = text
    for row in rows:
        cells = table.add_row().cells
        for cell, text in zip(cells, row):
            cell.text = text
    main_text.extend(headers)
    main_text.extend(cell for row in rows for cell in row)


def add_figure(document: DocumentType, filename: str, caption: str, *, max_height: float = 4.0) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    path = PROJECT_ROOT / "screenshots" / filename
    picture = paragraph.add_run().add_picture(str(path), width=Inches(6.5))
    if picture.height > Inches(max_height):
        picture.width = int(picture.width * (Inches(max_height) / picture.height))
        picture.height = Inches(max_height)
    picture._inline.docPr.set("descr", caption)
    label = document.add_paragraph(caption, style="Caption")
    label.alignment = WD_ALIGN_PARAGRAPH.CENTER


def add_reference(document: DocumentType, text: str, italic_title: str | None = None) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.left_indent = Inches(0.3)
    paragraph.paragraph_format.first_line_indent = Inches(-0.3)
    paragraph.paragraph_format.space_after = Pt(4)
    if italic_title and italic_title in text:
        before, after = text.split(italic_title, 1)
        paragraph.add_run(before)
        paragraph.add_run(italic_title).italic = True
        paragraph.add_run(after)
    else:
        paragraph.add_run(text)


def build_report() -> int:
    rows = DataLoader().load(DEFAULT_CSV)
    clean_result = DataCleaner().clean(rows)
    summary = {
        "records": sum(row.quantity for row in clean_result.items),
        "members": len({row.member_number for row in clean_result.items}),
        "items": len({row.item_name for row in clean_result.items}),
        "baskets": len({(row.member_number, row.purchase_date) for row in clean_result.items}),
    }
    popular_counts: Counter[str] = Counter()
    basket_members: dict[tuple[int, str], set[str]] = defaultdict(set)
    basket_sizes: Counter[tuple[int, str]] = Counter()
    member_purchases: Counter[int] = Counter()
    pair_counts: Counter[tuple[str, str]] = Counter()
    for row in clean_result.items:
        popular_counts[row.item_name] += row.quantity
        basket_key = (row.member_number, row.purchase_date)
        basket_members[basket_key].add(row.item_name)
        basket_sizes[basket_key] += row.quantity
        member_purchases[row.member_number] += row.quantity
    member_baskets: Counter[int] = Counter(member for member, _ in basket_members)
    daily_baskets: Counter[str] = Counter(purchase_date for _, purchase_date in basket_members)
    for names in basket_members.values():
        for left, right in combinations(sorted(names), 2):
            pair_counts[left, right] += 1
    item_graph = ItemCooccurrenceGraph(list(basket_members.values()))
    graph_hubs = item_graph.most_connected(3)
    example_recommendations = item_graph.recommend("whole milk", 5)
    graph_edge_count = sum(len(edges) for edges in item_graph.adjacency.values()) // 2
    possible_graph_edges = summary["items"] * (summary["items"] - 1) // 2
    most_popular_name, most_popular_count = sorted(
        popular_counts.items(), key=lambda pair: (-pair[1], pair[0])
    )[0]
    least_popular_name, least_popular_count = sorted(
        popular_counts.items(), key=lambda pair: (pair[1], pair[0])
    )[0]
    most_active_member, most_active_baskets = sorted(
        member_baskets.items(), key=lambda pair: (-pair[1], pair[0])
    )[0]
    most_purchasing_member, member_purchase_count = sorted(
        member_purchases.items(), key=lambda pair: (-pair[1], pair[0])
    )[0]
    busiest_day, busiest_day_baskets = sorted(
        daily_baskets.items(), key=lambda pair: (-pair[1], pair[0])
    )[0]
    (pair_left, pair_right), pair_baskets = sorted(
        pair_counts.items(), key=lambda pair: (-pair[1], pair[0])
    )[0]
    mean_basket_size = sum(basket_sizes.values()) / summary["baskets"]
    basket_presence = Counter(item for items in basket_members.values() for item in items)
    mean_distinct_items = len(clean_result.items) / summary["baskets"]
    baskets_with_repeats = sum(basket_sizes[key] > len(items) for key, items in basket_members.items())
    pair_share_given_right = pair_baskets / basket_presence[pair_right]
    pair_left_share = basket_presence[pair_left] / summary["baskets"]
    folds = evaluate()
    five_folds = evaluate(5)
    graph_rates = [fold.graph_rate for fold in folds]
    baseline_rates = [fold.baseline_rate for fold in folds]
    graph_mean, baseline_mean = mean(graph_rates), mean(baseline_rates)
    graph_wins = sum(fold.graph_rate > fold.baseline_rate for fold in folds)

    document = create_document()
    document.core_properties.author = ""
    document.core_properties.last_modified_by = ""
    document.core_properties.comments = ""
    document.core_properties.language = "en-GB"
    document.core_properties.created = datetime(2026, 12, 9, tzinfo=timezone.utc)
    document.core_properties.modified = datetime.now(timezone.utc)
    document.core_properties.title = "Supermarket Basket Analytics Reflective Report"
    document.core_properties.subject = "Individual Programming for AI assignment"
    section = document.sections[0]
    section.top_margin = Inches(0.75)
    section.bottom_margin = Inches(0.75)
    section.left_margin = Inches(0.9)
    section.right_margin = Inches(0.9)
    header = section.header.paragraphs[0]
    header.text = "WM9QF-15  |  Programming for Artificial Intelligence"
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("Supermarket Basket Report  |  ")
    number = OxmlElement("w:fldSimple")
    number.set(qn("w:instr"), "PAGE")
    footer._p.append(number)

    main_text: list[str] = []
    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("SUPERMARKET BASKET\nDATA AND ANALYTICS")
    run.bold = True
    run.font.size = Pt(23)
    run.font.color.rgb = BLUE
    main_text.append(run.text)
    subtitle = document.add_paragraph("Individual Programming for AI Report")
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    main_text.append(subtitle.text)
    document.add_paragraph()
    for text in (
        "Module: WM9QF-15 Programming for Artificial Intelligence",
        "Assessment: Individual Programming for AI Report",
        "Date: 9 December 2026",
    ):
        paragraph = document.add_paragraph(text)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        main_text.append(text)
    repository = document.add_paragraph("GitHub repository ")
    repository.alignment = WD_ALIGN_PARAGRAPH.CENTER
    link = OxmlElement("w:hyperlink")
    relation = repository.part.relate_to(GITHUB_REPOSITORY_URL, RT.HYPERLINK, is_external=True)
    link.set(qn("r:id"), relation)
    link.set(qn("w:history"), "1")
    link_run = repository.add_run(GITHUB_REPOSITORY_URL)
    link_run.font.color.rgb = BLUE
    link_run.underline = True
    link.append(link_run._r)
    repository._p.append(link)
    main_text.append(f"GitHub repository {GITHUB_REPOSITORY_URL}")
    word_count_paragraph = document.add_paragraph("Main report word count: calculating…")
    word_count_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_page_break()

    document.add_heading("Summary", level=1)
    main_text.append("Summary")
    add_paragraph(
        document,
        (
            f"Basketly uses FastAPI for its Python backend and Supabase for its hosted PostgreSQL "
            f"database. The backend serves the dashboard and runs CSV cleaning, request validation, "
            f"basket analytics and recommendations. The supplied CSV "
            f"(Anon., n.d.) has "
            f"{clean_result.source_rows:,} rows. The app checks for Member_number, Date and "
            f"itemDescription, cleans item names, converts dates and groups repeated "
            f"member-date-item rows into quantities. "
            f"The cleaned data has {summary['records']:,} item occurrences across "
            f"{len(clean_result.items):,} member-date-item lines, {summary['members']:,} members, "
            f"{summary['items']:,} items and {summary['baskets']:,} baskets. Users must "
            f"sign in to use the app. Analysts can explore the data and administrators can also "
            f"manage records and accounts. Passwords use Argon2id hashing and login tokens last "
            f"30 minutes. The file has only three "
            f"fields and supports analysis of purchases, products and dates."
        ),
        main_text,
    )

    sections = [
        (
            "1. Project Overview",
            (
                "The application supports two tasks: exploring basket activity and ranking groups "
                "of products that appear together. The dataset has member, date and item fields. "
                "A member and date identify an observed basket, so separate visits on the same day "
                "are merged. The dashboard exposes activity, basket sizes and pair counts. An offline "
                "evaluation checks whether the same graph can also rank useful recommendations."
            ),
        ),
        (
            "2. Requirement Analysis",
            (
                "The assessment requires CSV cleaning, SQL storage and querying, record edits, filters, "
                "visualisation, related-item suggestions and export (University of Warwick, n.d.-c). "
                "Dedicated views support usability. Request validation and rejected-row counts make "
                "invalid inputs visible. Separate cleaning, storage and ranking code supports maintenance. "
                "Record pagination limits browser payloads as the dataset grows."
            ),
        ),
        (
            "3. Software Design and Implementation",
            (
                "The application separates its responsibilities across classes. DataLoader reads the CSV, DataCleaner "
                "checks and tidies each row, and DataExporter saves a cleaned CSV. SQLAlchemy models "
                "describe users, members, items, baskets and basket items. BasketRepository reads and "
                "changes database records, ActivityLogger writes event logs, and ItemCooccurrenceGraph "
                "counts item pairs and makes suggestions. The browser sends HTTP requests to FastAPI. "
                "Routes validate inputs and call the repository or analytics code. The repository uses "
                "SQLAlchemy and the psycopg driver to connect to Supabase PostgreSQL through the "
                "server-side SUPABASE_DB_URL setting. FastAPI returns results for charts, filters and "
                "exports. Figure A1 shows the architecture. Figure A14 follows the application from "
                "configuration and startup through sign-in, role checks and the response. Appendix D "
                "maps the source files. Team tasks let staff coordinate basket data reviews. TaskService "
                "enforces owner, editor, viewer and administrator-reviewer permissions. Users can filter "
                "by assignee or creator and discuss tasks with mentions (Figure A16, Figure A17 and Appendix E). "
                "Membership changes and assignment writes lock the same list row so removing a member clears "
                "assignments atomically. The cleaner "
                "and graph can also run independently of the database. The repository "
                "takes a SQLAlchemy session, so integration tests can exercise the same methods with "
                "a disposable database. The recommendation route relies on the graph's public ranking "
                "method, leaving its adjacency representation internal. BasketRepository still handles "
                "both record changes and analytical queries. Separating those responsibilities would "
                "let the reporting queries change with fewer dependencies on CRUD code. These design "
                "choices apply the course material on object-oriented programming (Kayhani, 2026)."
            ),
        ),
        (
            "4. Dataset Preparation and Database Design",
            (
                f"The cleaning pipeline processed all {clean_result.source_rows:,} rows in the supplied dataset (Anon., n.d.). "
                f"The required fields were filled in, "
                f"and the dates were valid, from 1 January 2014 to 30 December 2015. There were "
                f"{clean_result.repeated_rows:,} extra rows for member, date and item combinations "
                f"that had appeared before. The cleaner keeps each repeat as a unit because the source "
                f"gives no way to distinguish duplicates from extra purchases. Counting distinct items "
                f"would change the size of {baskets_with_repeats:,} baskets and lower the mean from "
                f"{mean_basket_size:.2f} to {mean_distinct_items:.2f}. The graph already uses item "
                f"presence, so this choice changes volume measures without changing pair counts. "
                f"The cleaner normalises whitespace and case, rejects blank fields, invalid dates "
                f"and non-positive member numbers, and converts dates to ISO format. It rejected "
                f"{clean_result.rejected_rows} rows in this file. The cleaned rows are saved in "
                f"data/cleaned_basket_items.csv. This work also draws on class material about file "
                f"handling and exceptions (University of Warwick, n.d.-a)."
            ),
        ),
    ]
    for heading, text in sections:
        document.add_heading(heading, level=1)
        main_text.append(heading)
        add_paragraph(document, text, main_text)

    document.add_heading("Relational schema", level=2)
    main_text.append("Relational schema")
    add_table(
        document,
        ["Table", "Purpose and key constraints"],
        [
            ["users", "Unique username and email, password hash, role, active status and session version."],
            ["account_audit_events", "Optional actor and target accounts, action, reason and timestamp."],
            ["private_datasets", "One cleaned CSV per account. The owner ID is the primary and foreign key, with records stored as JSONB."],
            ["members", "Primary key is member_number."],
            ["items", "Primary key is item_id; item_name is unique."],
            ["transactions", "Primary key is transaction_id; member_number is a foreign key; one row per member/date."],
            ["basket_items", "Foreign keys link a transaction and item; both IDs form the primary key; quantity must be positive."],
        ],
        main_text,
    )
    add_paragraph(
        document,
        "The basket_items composite key enforces one line per item per basket. Keeping quantity on "
        "that line allows item volume to use SUM(quantity), while counting transactions gives basket "
        "activity (Croft, 2026b). Adding the same item increments quantity. An update replaces the "
        "quantity, and deleting the last item removes the empty basket. Alembic migration 0001 can "
        "create the schema or add the users table while preserving existing basket rows. Migration "
        "0002 preserves existing accounts, gives them analyst permissions and enables row-level "
        "security on the project tables. Migration 0003 adds the private dataset table with row-level "
        "security and allows audit events without an account target. FastAPI uses the table owner "
        "connection and enforces ownership in queries (Supabase, n.d.-d). Reloading "
        "the CSV replaces the shared basket data. Indexes cover member, transaction date and the item "
        "foreign key. The item-name filter uses contains matching, so the foreign-key index alone "
        "does not establish its performance. ISO date strings support ordered range comparisons, "
        "but the database column leaves date validation to the application. Figure A13 shows the basket "
        "and account tables. Migration 0004 adds four collaboration tables. Figure A18 shows "
        "their keys, types and links to accounts. The hosted upgrade preserved existing table counts.",
        main_text,
    )
    sections_after_schema = [
        (
            "5. Data Structures and Algorithms",
            (
                "Each product is a node in an undirected graph. Edge weights count shared baskets, "
                "so two units of one item add at most one co-occurrence with another product. "
                "The adjacency list gives direct access to an item's neighbours and stores "
                f"{graph_edge_count:,} of {possible_graph_edges:,} possible edges. Recommendations "
                "rank partners by shared baskets and break ties alphabetically. For whole milk, the top results "
                f"are {', '.join(f'{name} ({count})' for name, count in example_recommendations)}. "
                f"The three items with the largest total pair counts are "
                f"{', '.join(f'{name} ({score})' for name, score in graph_hubs)}. This total counts "
                "all pairings, including repeat co-occurrences. Construction enumerates k(k−1)/2 "
                "pairs for a basket with k distinct items. With R input lines, construction takes "
                "O(R + Σk²) with fixed-cost item comparisons. Graph storage "
                "is O(V + E) for V items and E observed pairs. The heap-based top-k selection runs in "
                "O(d log(k+1)) for k below the number of neighbours d, after the graph is built. "
                "Sorting all d neighbours is appropriate when all are requested. The SQL self-join "
                "in Appendix C uses an ID order to count each pair once and reproduces the top pair "
                "through a separate implementation. This applies the graph and complexity concepts "
                "covered in class (Croft, 2026a)."
            ),
        ),
        (
            "6. Analytics, Visualisation, and AI Relevance",
            (
                f"The cleaned data has {summary['records']:,} item records, "
                f"{summary['members']:,} members, {summary['items']:,} items and "
                f"{summary['baskets']:,} baskets. {most_popular_name} appears most often "
                f"({most_popular_count:,} records), while {least_popular_name} appears least "
                f"often ({least_popular_count:,}). Member {most_active_member} has the most "
                f"baskets ({most_active_baskets:,}), and member {most_purchasing_member} has "
                f"the most item records ({member_purchase_count:,}). The busiest date is "
                f"{busiest_day}, with {busiest_day_baskets:,} baskets. The most common pair is "
                f"{pair_left} and {pair_right}, found together in {pair_baskets:,} baskets. "
                f"Although this pair leads by count, {pair_left} appeared in {pair_share_given_right:.1%} "
                f"of baskets containing {pair_right} and {pair_left_share:.1%} of all baskets. "
                f"The high count therefore reflects common items and provides weak evidence for promoting "
                f"this specific pairing. The dashboard has three "
                f"visuals: a bar chart of popular items, a line chart of monthly baskets and a bar "
                f"chart of basket sizes (Figure A2). Analysts can sort the item chart to compare the "
                f"most and least purchased products (Government Analysis Function, n.d.). "
                f"The User guide explains how to use filters and interpret quantities, basket counts "
                f"and co-purchases (Figure A12). The basket-size chart shows the first 12 size "
                f"groups, and the line chart shows the latest 12 months; the API can return the full "
                f"series. Figure A4 shows item pairs ranked by shared baskets. Users can filter by "
                f"member, item, date range or minimum basket size and export matching rows to CSV "
                f"(Figure A3). Figure A5 shows the administrator form for managing records. The API also provides "
                f"daily counts and per-member basket and item totals."
            ),
        ),
        (
            "7. Testing and Debugging",
            (
                "Earlier checks caught two counting problems. Counting each cleaned line inflated "
                "basket totals. The corrected count uses each member and date once. The graph omitted "
                "items from single-item baskets, so node creation now precedes pair counting. Verification used "
                "unittest (Croft, 2026c; Python Software Foundation, n.d.). All 38 tests passed, "
                "including 12 local and 26 integration tests (Figure A6 and Figure A7). Isolated PostgreSQL 17.11 "
                "tests covered authentication, CRUD, recommendations, list-role isolation and migration. "
                "PostgreSQL initially rejected purchase creation because the lookup "
                "compared a text column with a date. Using the same ISO date string for lookup and "
                "insertion fixed the mismatch. The create form now retains its reference across the "
                "server request so it can reset and refresh the list after a save. Sign-in buttons "
                "become available after the submit handlers load, and the forms use POST. "
                "Dependency deprecation warnings remain."
            ),
        ),
        (
            "8. External Tools, Libraries, and AI Use",
            (
                "The application uses FastAPI for the web service and authentication (FastAPI, n.d.-b), SQLAlchemy "
                "for the database (SQLAlchemy, n.d.-b), Alembic for migrations (Alembic, n.d.) "
                "and Supabase for hosted PostgreSQL (Supabase, n.d.-b). Supabase's Data API and managed "
                "authentication can simplify applications centred on database reads, writes and sign-in "
                "(Supabase, n.d.-a; Supabase, n.d.-c). This project uses FastAPI routes and application-managed "
                "authentication to keep the custom CSV processing, validation and graph ranking in Python. "
                "The Python tests exercise this logic through the application and provide evidence for the "
                "programming outcomes. This design requires running the web service alongside the hosted "
                "database. The app "
                "also uses pwdlib for password hashing, PyJWT for login tokens and python-dotenv "
                "for local settings (python-dotenv, n.d.). A setup tool reads the database password "
                "without echoing it. The ignored .env holds credentials, and .env.example lists blank "
                "settings for setup. "
                "A local SQLite file would simplify installation. PostgreSQL allows the application and "
                "its integration tests to use the same database engine, at the cost "
                "of provisioning and credentials. The standard CSV library is sufficient for the "
                "three input fields, and a custom adjacency list keeps the co-occurrence logic small "
                "enough to inspect directly."
            ),
        ),
        (
            "9. Critical Reflection and Future Improvements",
            (
                "Role separation protects the shared dataset from edits by analysts. A larger deployment "
                "could separate dataset editors from account moderators and require an additional factor "
                "for administrator sign-in. The next database change would be a DATE "
                "column after validating legacy strings, so PostgreSQL can enforce calendar dates. "
                "The purchase-creation failure showed the cost of keeping date types aligned by "
                "convention. The graph rebuilds on every lookup, which reflects edits immediately "
                "but repeats the database read and pair counts. Before caching, measure response "
                "times at different basket volumes and verify invalidation after import and CRUD. "
                "Administrator review gives staff a way to resolve disputes but exposes list discussions to "
                "administrators. A larger deployment could log review access and define comment retention. "
                "For recommendation ranking, the tested popularity baseline is the stronger starting "
                "point. Compare any alternative with that baseline on later dates and report results "
                "for common and rare items separately. Receipt identifiers would improve both "
                "evaluations by distinguishing visits on the same day."
            ),
        ),
        (
            "10. Conclusion",
            (
                "The application links validated CSV import, relational storage and a dashboard. "
                "The graph gives inspectable pair counts, while held-out evaluation shows why a "
                "simple comparator matters for recommendations. Improving basket identification and "
                "controlling write access take priority over adding more ranking features."
            ),
        ),
    ]
    for heading, text in sections_after_schema:
        document.add_heading(heading, level=1)
        main_text.append(heading)
        add_paragraph(document, text, main_text)
        if heading.startswith("7."):
            validation_sections = [
                (
                    "7.1 HTTP validation and exception handling",
                    "FastAPI and Pydantic validate types, date formats, positive counts and item "
                    "name length before database writes (FastAPI, n.d.-a; Pydantic, n.d.). The route "
                    "returns HTTP 422 for a reversed date range. HTTPException translates a missing "
                    "source CSV to 400 with a generic message and a missing basket item to 404. "
                    "Authentication returns 401 for missing or invalid credentials, and duplicate "
                    "accounts return 409. The integration test checks status codes and response "
                    "details and verifies that the basket summary stays unchanged (Figure A8). "
                    "Database errors return a reference linked to the route and SQLSTATE in the server log.",
                ),
                (
                    "7.2 SQL injection prevention",
                    "SQL injection is addressed in the repository that supplies the graph and the "
                    "dashboard. SQLAlchemy sends user values as bound parameters, separate from SQL "
                    "syntax (SQLAlchemy, n.d.-a). Login lookups and item filters use ORM expressions. "
                    "The query-example route maps names to fixed SELECT statements and returns 404 "
                    "for unknown names. Figure A9 shows that PostgreSQL received the apostrophe in "
                    "an item name as a parameter. It also shows an unlisted query returning 404 and "
                    "the unchanged basket summary. The graph processes item names in Python.",
                ),
                (
                    "7.3 Ten-fold recommendation evaluation",
                    f"The evaluation grouped baskets by member, shuffled member IDs with seed {SEED} and split "
                    f"them into {FOLDS} folds. Each fold rebuilt the graph and the basket-frequency "
                    "baseline on the other nine folds, keeping each member entirely in one partition "
                    "(scikit-learn developers, n.d.). Each distinct item in a held-out basket was "
                    "used in turn as the known item. Baskets with fewer than two distinct items were "
                    "excluded from scoring. Hit@5 measures how often a top-five suggestion matches "
                    "any of the remaining items. The baseline recommends the most frequent training "
                    "items, excluding the known item. "
                    f"The evaluation scored {sum(fold.eligible_baskets for fold in folds):,} baskets "
                    f"and {sum(fold.queries for fold in folds):,} queries. Mean fold Hit@5 was "
                    f"{graph_mean:.2%} for the graph and {baseline_mean:.2%} for popularity, a "
                    f"{(baseline_mean - graph_mean) * 100:.2f}-percentage-point gap. The graph won "
                    f"{graph_wins} of {FOLDS} folds (Appendix B). This evaluates completion of observed "
                    "baskets for held-out members. Future-period performance and recommendation uptake "
                    "would require different evidence. A separate five-fold run on the same data recorded "
                    f"{mean(fold.graph_rate for fold in five_folds):.2%} for the graph and "
                    f"{mean(fold.baseline_rate for fold in five_folds):.2%} for popularity (Appendix B.2).",
                ),
                (
                    "7.4 Account security and moderation",
                    "FastAPI validates signed JWTs and checks the current role and account status in PostgreSQL "
                    "(OWASP, n.d.-a). Settings verifies the current password before replacing its hash (Figure A11). "
                    "Password changes, blocking, session revocation and role changes invalidate earlier tokens "
                    "through a stored session version (OWASP, n.d.-c). Administrators can block or unblock analysts, "
                    "promote active analysts and demote another administrator (Figure A10). Moderation requires "
                    "a reason. Audit records cover moderation, failed sign-ins for known accounts and shared basket-item "
                    "deletions (OWASP, n.d.-b).",
                ),
                (
                    "7.5 Admin overview and user guidance",
                    "The booking project uses role-specific views and highlights work needing administrator "
                    "attention (Group Project Team, 2026). Basketly applies that approach through a summary "
                    "of active and blocked analysts and moderation actions in the past seven days. Admins "
                    "can filter the audit log by account and action (Figure A10). The guide explains "
                    "role permissions and account privacy (Figure A12). My dataset lets users upload, preview, replace, "
                    "export and remove an owner-only CSV (Figure A15). The server validates its format and applies a "
                    "2 MiB limit (OWASP, n.d.-d). Appendix E sets out the CRUD permissions.",
                ),
                (
                    "7.6 Demo accounts",
                    "The demonstration environment includes two accounts: admin (administrator) and user "
                    "(analyst), showing role-based access. Their login credentials are intentionally "
                    "excluded from this report and the public repository.",
                ),
            ]
            for subheading, detail in validation_sections:
                document.add_heading(subheading, level=2)
                main_text.append(subheading)
                add_paragraph(document, detail, main_text)
        if heading.startswith("8."):
            ai_heading = "8.1 AI-use disclosure"
            document.add_heading(ai_heading, level=2)
            main_text.append(ai_heading)
            add_paragraph(
                document,
                "The coursework brief permits AI Collaboration for specific tasks and requires "
                "the student to critically evaluate and modify AI-generated material used in the "
                "submission (University of Warwick, n.d.-e). OpenAI Codex assisted with report drafting "
                "and revision, literature and citation checks, the grouped evaluation script, integration "
                "tests, the PostgreSQL date fix, account controls, shared task design and code, and capture of "
                "the test and dashboard outputs. Earlier "
                "project disclosure records GitHub Copilot assistance with design and selected code. "
                "Appendix C identifies the files and evidence used to verify these contributions. "
                "Warwick's guidance also calls for disclosure through the submission procedure "
                "(University of Warwick, n.d.-b).",
                main_text,
            )

    document.add_page_break()
    document.add_heading("References", level=1)
    references = [
        (
            "Alembic (n.d.) ‘Tutorial’. Alembic documentation. Available from: "
            "https://alembic.sqlalchemy.org/en/latest/tutorial.html (Accessed: 9 December 2026).",
            "Tutorial",
        ),
        (
            "Anon. (n.d.) Supermarket_dataset_PAI.csv [Dataset]. Supplied for WM9QF-15 "
            "Programming for Artificial Intelligence.",
            "Supermarket_dataset_PAI.csv",
        ),
        (
            "Croft, D. (2026a) ‘Fundamentals of Algorithms’ [Lecture slides]. WM9QF-15 "
            "Programming for Artificial Intelligence, Week 3. University of Warwick.",
            "Fundamentals of Algorithms",
        ),
        (
            "Croft, D. (2026b) ‘Structured Query Language’ [Lecture slides]. WM9QF-15 Programming for Artificial "
            "Intelligence, Week 3. University of Warwick.",
            "Structured Query Language",
        ),
        (
            "Croft, D. (2026c) ‘Testing Python’ [Lecture slides]. WM9QF-15 Programming for "
            "Artificial Intelligence, Week 3. University of Warwick.",
            "Testing Python",
        ),
        (
            "FastAPI (n.d.-a) ‘Handling Errors’. Available from: "
            "https://fastapi.tiangolo.com/tutorial/handling-errors/ (Accessed: 9 December 2026).",
            "Handling Errors",
        ),
        (
            "FastAPI (n.d.-b) ‘OAuth2 with Password (and hashing), Bearer with JWT tokens’. "
            "Available from: https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/ "
            "(Accessed: 9 December 2026).",
            "OAuth2 with Password (and hashing), Bearer with JWT tokens",
        ),
        (
            "Government Analysis Function (n.d.) ‘Accessible charts: a checklist of the basics’. "
            "Available from: https://analysisfunction.civilservice.gov.uk/policy-store/charts-a-checklist/ "
            "(Accessed: 9 December 2026).",
            "Accessible charts: a checklist of the basics",
        ),
        (
            "Group Project Team (2026) ‘Campus Learning Resource Booking System’ [Group presentation]. "
            "WM9QF-15 Programming for Artificial Intelligence. University of Warwick. Slides 8, 25 and 33.",
            "Campus Learning Resource Booking System",
        ),
        (
            "Kayhani, A. (2026) ‘Classes and Object-oriented Programming’ [Lecture slides]. "
            "WM9QF-15 Programming for Artificial Intelligence, Week 2. University of Warwick.",
            "Classes and Object-oriented Programming",
        ),
        (
            "OWASP (n.d.-a) ‘Authorization Cheat Sheet’. Available from: "
            "https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "Authorization Cheat Sheet",
        ),
        (
            "OWASP (n.d.-b) ‘Logging Cheat Sheet’. Available from: "
            "https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "Logging Cheat Sheet",
        ),
        (
            "OWASP (n.d.-c) ‘Session Management Cheat Sheet’. Available from: "
            "https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "Session Management Cheat Sheet",
        ),
        (
            "OWASP (n.d.-d) ‘File Upload Cheat Sheet’. Available from: "
            "https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "File Upload Cheat Sheet",
        ),
        (
            "Pydantic (n.d.) ‘Fields’. Available from: "
            "https://docs.pydantic.dev/latest/concepts/fields/ (Accessed: 9 December 2026).",
            "Fields",
        ),
        (
            "Python Software Foundation (n.d.) ‘unittest — Unit testing framework’. Available from: "
            "https://docs.python.org/3/library/unittest.html (Accessed: 9 December 2026).",
            "unittest — Unit testing framework",
        ),
        (
            "python-dotenv (n.d.) ‘Getting Started’. Available from: "
            "https://bbc2.github.io/python-dotenv/ (Accessed: 9 December 2026).",
            "Getting Started",
        ),
        (
            "scikit-learn developers (n.d.) ‘Cross-validation iterators for grouped data’. "
            "Available from: https://scikit-learn.org/stable/modules/cross_validation.html"
            "#cross-validation-iterators-for-grouped-data (Accessed: 9 December 2026).",
            "Cross-validation iterators for grouped data",
        ),
        (
            "SQLAlchemy (n.d.-a) ‘bindparam’. SQLAlchemy 2.0 Documentation. Available from: "
            "https://docs.sqlalchemy.org/en/20/core/sqlelement.html#sqlalchemy.sql.expression.bindparam "
            "(Accessed: 9 December 2026).",
            "‘bindparam’",
        ),
        (
            "SQLAlchemy (n.d.-b) ‘ORM Quick Start’. SQLAlchemy 2.0 Documentation. Available from: "
            "https://docs.sqlalchemy.org/en/20/orm/quickstart.html (Accessed: 9 December 2026).",
            "ORM Quick Start",
        ),
        (
            "Supabase (n.d.-a) ‘Auth’. Supabase Documentation. Available from: "
            "https://supabase.com/docs/guides/auth (Accessed: 9 December 2026).",
            "‘Auth’",
        ),
        (
            "Supabase (n.d.-b) ‘Database’. Supabase Documentation. Available from: "
            "https://supabase.com/docs/guides/database/overview (Accessed: 9 December 2026).",
            "Database",
        ),
        (
            "Supabase (n.d.-c) ‘Data REST API’. Supabase Documentation. Available from: "
            "https://supabase.com/docs/guides/api (Accessed: 9 December 2026).",
            "Data REST API",
        ),
        (
            "Supabase (n.d.-d) ‘Row Level Security’. Supabase Documentation. Available from: "
            "https://supabase.com/docs/guides/database/postgres/row-level-security "
            "(Accessed: 9 December 2026).", "Row Level Security",
        ),
        (
            "University of Warwick (n.d.-a) ‘Activity 1: File Handling, Exception Handling and "
            "Advanced Structures’ [Class activity]. WM9QF-15 Programming for Artificial "
            "Intelligence, Week 2. Course material.",
            "Activity 1: File Handling, Exception Handling and Advanced Structures",
        ),
        (
            "University of Warwick (n.d.-b) ‘Artificial Intelligence’. "
            "Available from: https://warwick.ac.uk/students/academic-essentials/academic-integrity/"
            "artificial-intelligence/ (Accessed: 9 December 2026).",
            "‘Artificial Intelligence’",
        ),
        (
            "University of Warwick (n.d.-c) ‘PAI WM9QF-15 Individual Assessment Scenario’ "
            "[Assessment scenario]. WM9QF-15 Programming for Artificial Intelligence. "
            "Course material.",
            "PAI WM9QF-15 Individual Assessment Scenario",
        ),
        (
            "University of Warwick (n.d.-d) ‘PAI WM9QF-15 PGT 100-Point Student-facing Marking "
            "Rubric’ [Assessment rubric]. WM9QF-15 Programming for Artificial Intelligence. "
            "Course material.",
            "PAI WM9QF-15 PGT 100-Point Student-facing Marking Rubric",
        ),
        (
            "University of Warwick (n.d.-e) ‘PAI WM9QF-15 Individual – Coursework Brief and Front Sheet "
            "PGT’ [Coursework brief]. WM9QF-15 Programming for Artificial Intelligence. Course material.",
            "PAI WM9QF-15 Individual – Coursework Brief and Front Sheet PGT",
        ),
    ]
    for reference, italic_title in references:
        add_reference(document, reference, italic_title)

    document.add_page_break()
    document.add_heading("Appendix A. Figures and test evidence", level=1)
    document.add_paragraph(
        "Figure A1 comes from the project architecture diagram. Figures A2–A5 show the application "
        "using the supplied coursework data. Figures A6–A9 show captured verification output "
        "from the local Python and PostgreSQL runs. Figures A10–A12 show the account workflow "
        "using synthetic test profiles. Figures A13 and A14 document the database schema and runtime flow. "
        "Figure A15 shows a private dataset. Figures A16 and A17 show synthetic team tasks and "
        "comments. Figure A18 documents the collaboration tables."
    )
    figures = [
        ("architecture_schema.png", "Figure A1. Application architecture and relational schema."),
        ("dashboard.png", "Figure A2. Overview dashboard with item, monthly and basket-size charts."),
        ("filters.png", "Figure A3. Record filters and CSV export."),
        ("relationships.png", "Figure A4. Co-purchase rankings and item suggestions."),
        ("management.png", "Figure A5. Administrator controls for adding, updating and deleting shared basket items."),
        ("unit_tests.png", "Figure A6. Output from 12 passing local tests."),
        ("integration_tests.png", "Figure A7. Output from 26 passing PostgreSQL integration tests."),
        ("http_validation.png", "Figure A8. HTTP error responses and unchanged basket summary."),
        ("sql_parameter_binding.png", "Figure A9. PostgreSQL parameter binding and query allowlisting."),
        ("admin_accounts.png", "Figure A10. Administrator account list, moderation, role controls and filtered audit history."),
        ("account_settings.png", "Figure A11. Analyst profile and password settings."),
        ("user_guide.png", "Figure A12. In-app guidance for analysts."),
    ]
    for index, (filename, caption) in enumerate(figures):
        if index in {2, 4, 6, 7, 9, 11}:
            document.add_page_break()
        add_figure(document, filename, caption, max_height=6.6 if index == 6 else 4.0)
    document.add_page_break()
    document.add_heading("A.1 Basket and account schema", level=2)
    document.add_paragraph("The seven basket and account tables were in place at revision 0003. Figure A18 covers the tables added in revision 0004.")
    add_figure(document, "database_schema.png",
               "Figure A13. PostgreSQL column types, keys and relationships for baskets and accounts.", max_height=6.8)
    document.add_page_break()
    document.add_heading("A.2 Program flow", level=2)
    add_figure(document, "program_flow.png",
               "Figure A14. Startup, authentication, role checks and application requests.", max_height=6.8)
    document.add_page_break()
    document.add_heading("A.3 Analyst dataset management", level=2)
    add_figure(document, "private_dataset.png",
               "Figure A15. Create or replace an analyst’s CSV, read its preview, export it, or remove it.",
               max_height=6.8)
    document.add_page_break()
    document.add_heading("A.4 Collaboration workflow", level=2)
    add_figure(document, "team_tasks.png",
               "Figure A16. List owner view with viewer and editor access, task assignment and filter controls.", max_height=5.3)
    document.add_page_break()
    add_figure(document, "task_thread.png",
               "Figure A17. Task thread showing collaborator mentions and administrator feedback.", max_height=6.2)
    document.add_page_break()
    add_figure(document, "collaboration_schema.png",
               "Figure A18. Datatypes and keys for task lists, memberships, assignments and comments.", max_height=6.8)

    document.add_page_break()
    document.add_heading("Appendix B. Recommendation evaluation", level=1)
    document.add_heading("B.1 Ten-fold evaluation", level=2)
    document.add_paragraph(
        "One test fold per row. Each member appears in exactly one test fold. Standard deviations "
        "summarise variation between the ten fold scores."
    )
    add_table(
        document,
        ["Fold", "Test members", "Test baskets", "Scored baskets", "Queries", "Graph Hit@5", "Popularity Hit@5"],
        [
            [str(fold.fold), f"{fold.test_members:,}", f"{fold.test_baskets:,}",
             f"{fold.eligible_baskets:,}", f"{fold.queries:,}", f"{fold.graph_rate:.2%}",
             f"{fold.baseline_rate:.2%}"]
            for fold in folds
        ],
        [],
    )
    document.add_paragraph(
        f"Mean and standard deviation (percentage points). Graph {graph_mean:.2%}, "
        f"SD {stdev(graph_rates) * 100:.2f}. Popularity {baseline_mean:.2%}, "
        f"SD {stdev(baseline_rates) * 100:.2f}. Counts are reproducible with validate_recommendations.py."
    )
    document.add_page_break()
    document.add_heading("B.2 Five-fold confirmation", level=2)
    document.add_paragraph(
        "The five-fold run uses the same dataset, member grouping, seed and Hit@5 calculation. "
        "It checks whether the conclusion holds with a different number of folds."
    )
    add_table(
        document,
        ["Fold", "Test baskets", "Queries", "Graph Hit@5", "Popularity Hit@5"],
        [[str(fold.fold), f"{fold.test_baskets:,}", f"{fold.queries:,}", f"{fold.graph_rate:.2%}",
          f"{fold.baseline_rate:.2%}"] for fold in five_folds],
        [],
    )

    document.add_page_break()
    document.add_heading("Appendix C. SQL and implementation evidence", level=1)
    document.add_heading("C.1 Most frequent item pair", level=2)
    query = document.add_paragraph(
        "SELECT LEAST(i1.item_name, i2.item_name) AS item_a,\n"
        "       GREATEST(i1.item_name, i2.item_name) AS item_b,\n"
        "       COUNT(DISTINCT b1.transaction_id) AS baskets_together\n"
        "FROM basket_items b1 JOIN basket_items b2\n"
        "  ON b1.transaction_id = b2.transaction_id AND b1.item_id < b2.item_id\n"
        "JOIN items i1 ON i1.item_id = b1.item_id\n"
        "JOIN items i2 ON i2.item_id = b2.item_id\n"
        "GROUP BY i1.item_id, i2.item_id\n"
        "ORDER BY baskets_together DESC, item_a, item_b LIMIT 1"
    )
    for run in query.runs:
        run.font.name = "Courier New"
        run.font.size = Pt(8)
    add_table(document, ["item_a", "item_b", "baskets_together"],
              [[pair_left, pair_right, str(pair_baskets)]], [])
    document.add_heading("C.2 Rubric mapping", level=2)
    document.add_paragraph("Evidence is mapped to the published rubric (University of Warwick, n.d.-d).")
    rubric_rows = [
        ["LO1", "Modular design, adjacency list and heap ranking", "Sections 3 and 5, Figure A1, basket_app/analytics.py"],
        ["LO2", "CSV validation, browser workflow, tests and evaluation", "Sections 4, 6 and 7, Figures A2–A8, tests/ and validate_recommendations.py"],
        ["LO3", "Relational constraints, migrations, CRUD and safe SQL", "Sections 4 and 7.2, Figure A9, Appendix C.1 and migrations/"],
    ]
    add_table(document, ["Area", "Evidence", "Location"], rubric_rows, [])
    document.add_heading("C.3 Reproducing the results", level=2)
    document.add_paragraph(
        "README.md describes setup for the application and the disposable PostgreSQL test database. "
        "Run python -m unittest discover -s tests -v from the project folder. The database tests use "
        "SUPABASE_TEST_DB_URL and recreate tables in that test database. Run python validate_recommendations.py "
        "to regenerate the ten-fold output, or add --folds 5 for the five-fold CSV. Run python "
        "export_cleaned_data.py to recreate the cleaned data."
    )
    document.add_heading("C.4 Functional verification", level=2)
    document.add_paragraph(
        "Five fresh suite runs each passed 38 tests, including 26 against disposable PostgreSQL. "
        "An earlier Chromium run checked sign-in and sign-out, sample import, charts, filters, pagination, "
        "CSV export, query examples, recommendations, shared basket CRUD, private dataset CRUD and "
        "isolation, account moderation, audit filters, the guide and password change. "
        "The collaboration run tested owner invitations, editor filters and updates, mentions, administrator "
        "review, viewer restrictions and removal of access."
    )

    document.add_page_break()
    document.add_heading("Appendix D. Project file management", level=1)
    add_table(
        document,
        ["Area", "Files and folders", "Purpose"],
        [
            ["Setup and startup", "README.md, requirements.txt, .env.example, main.py, basket_app/main.py",
             "Install dependencies, configure the environment, and start FastAPI. The root entry point exposes the app."],
            ["Dashboard", "frontend/index.html, frontend/static/",
             "Page structure, styles and browser code. The dashboard calls the FastAPI routes."],
            ["API and accounts", "basket_app/ (api.py, auth.py, personal_data.py, schemas.py, security.py, admin_setup.py)",
             "Analytics, shared baskets and private datasets, validation, passwords, sessions and administrator setup."],
            ["Team tasks", "basket_app/tasks.py, basket_app/task_service.py, frontend/static/tasks.js",
             "Task routes, list permissions, assignment and comments."],
            ["Database", "basket_app/database.py, models.py, repositories.py, migrations/, alembic.ini",
             "Database sessions, relational models, queries and versioned schema changes."],
            ["Cleaning and ranking", "basket_app/pipeline.py, basket_app/analytics.py, export_cleaned_data.py",
             "Validate and group basket lines, export the cleaned CSV and rank co-purchased items."],
            ["Inputs and evaluation", "data/Supermarket_dataset_PAI.csv, data/cleaned_basket_items.csv, data/recommendation_cross_validation.csv, validate_recommendations.py",
             "Keep the supplied CSV as the input. The export and evaluation scripts regenerate the derived files."],
            ["Verification", "tests/, screenshots/",
             "Test cases, captured results and the diagrams embedded in the report."],
            ["Report", "generate_report.py, PAI_Basket_Analytics_Report.docx",
             "Edit the report source and regenerate the Word submission with the stored figures."],
        ],
        [],
    )
    document.add_paragraph(
        "Git tracks source files, migration revisions, coursework data and report evidence. "
        "The local .env holds credentials, .venv contains installed dependencies, and data/activity.log "
        "records runtime events. The project excludes these local files from Git."
    )

    document.add_page_break()
    document.add_heading("Appendix E. CRUD permissions", level=1)
    add_table(
        document,
        ["Resource", "Create", "Read", "Update", "Delete"],
        [
            ["Shared baskets", "Admin imports the sample or adds a line.",
             "Both roles browse and export records.", "Admin changes quantity.",
             "Admin removes a line. The action is audited (Figure A5)."],
            ["Private CSV", "Both roles upload their own CSV.",
             "The owner previews and exports it.", "The owner replaces it.",
             "The owner removes it (Figure A15)."],
            ["Accounts", "Anyone can register while enabled.",
             "Users see their own profile. Admins list accounts.",
             "Users change their own password. Admins manage account access and roles.",
             "Blocking retains the account and audit history (Figures A10 and A11)."],
            ["Team tasks", "Signed-in users create lists. Owners and editors add tasks.",
             "Owners, invited members and admin reviewers see list tasks and comments.",
             "Owners and editors edit tasks and assign active members. Owners manage access.",
             "Owners and editors delete tasks and their comments (Figure A16)."],
        ],
        [],
    )
    document.add_paragraph(
        "Private CSV access uses the authenticated account ID, including for administrators. "
        "Set ALLOW_REGISTRATION=false and restart FastAPI to close public sign-up. "
        "Existing users can still sign in and use their assigned permissions."
    )
    document.add_paragraph(
        "Owners, editors and admin reviewers can post task comments. Viewer access is read-only. "
        "Mentions appear in the thread (Figure A17). Removing a member clears their assignments while "
        "preserving their authored tasks and comments. List permissions do not confer access to private CSVs."
    )

    word_count = sum(len(re.findall(r"\b[\w'-]+\b", text)) for text in main_text)
    if word_count > MAX_MAIN_WORDS:
        raise ValueError(
            f"Main report has {word_count:,} words; the maximum is {MAX_MAIN_WORDS:,}."
        )
    word_count_paragraph.text = (
        f"Main report word count: {word_count:,} / {MAX_MAIN_WORDS:,} "
        "(references and appendix excluded)"
    )
    document.save(str(OUTPUT_PATH))
    return word_count


if __name__ == "__main__":
    print(f"Created {OUTPUT_PATH} ({build_report():,} main-report words).")
