import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev

from docx import Document as create_document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.document import Document as DocumentType
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph

from basket_app.analytics import ItemCooccurrenceGraph
from basket_app.pipeline import DataCleaner, DataLoader
from validate_recommendations import FOLDS, SEED, evaluate


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_CSV = PROJECT_ROOT / "data" / "Supermarket_dataset_PAI.csv"
OUTPUT_PATH = PROJECT_ROOT / "PAI_Basket_Analytics_Report.docx"
BLUE = RGBColor(31, 78, 121)
MAX_MAIN_WORDS = 2800
MAX_IMAGE_HEIGHT = Inches(4.0)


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


def add_report_picture(paragraph: Paragraph, image_path: Path, width: float) -> None:
    picture = paragraph.add_run().add_picture(str(image_path), width=Inches(width))
    if picture.height > MAX_IMAGE_HEIGHT:
        scale = MAX_IMAGE_HEIGHT / picture.height
        picture.height = MAX_IMAGE_HEIGHT
        picture.width = int(picture.width * scale)


def add_figure(document: DocumentType, filename: str, caption: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    add_report_picture(paragraph, PROJECT_ROOT / "screenshots" / filename, width=6.5)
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
    folds = evaluate()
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
    word_count_paragraph = document.add_paragraph("Main report word count: calculating…")
    word_count_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_page_break()

    document.add_heading("Summary", level=1)
    main_text.append("Summary")
    add_paragraph(
        document,
        (
            f"I built a web app to explore the supermarket basket data. It has a browser dashboard, "
            f"a FastAPI web service and a Supabase PostgreSQL database. The supplied CSV "
            f"(Anon., n.d.) has "
            f"{clean_result.source_rows:,} rows. The app checks for Member_number, Date and "
            f"itemDescription, cleans item names, converts dates and groups repeated "
            f"member-date-item rows into quantities. "
            f"The cleaned data has {summary['records']:,} item occurrences across "
            f"{len(clean_result.items):,} member-date-item lines, {summary['members']:,} members, "
            f"{summary['items']:,} items and {summary['baskets']:,} baskets. Users must "
            f"sign in to use the app. Passwords are stored as Argon2id hashes, passwords must be "
            f"at least 12 characters, and login tokens last 30 minutes. The database migration "
            f"tool can add the user table without removing basket data. The file has only three "
            f"fields, so I do not make claims about prices, sales or customer backgrounds."
        ),
        main_text,
    )

    sections = [
        (
            "1. Project and AI",
            (
                "I built the app to make the data easier to explore and prepare for possible AI work. "
                "I count all rows for one member on one date as a basket. This lets me compare basket "
                "sizes and items bought together, but it may join separate visits because the file "
                "has no receipt number or visit time. The dashboard shows popular items, monthly "
                "activity, basket sizes, active members, common item pairs and suggestions. These "
                "summaries could help with future association-rule work, but I did not train an AI "
                "model. Better receipt details would make the results more reliable."
            ),
        ),
        (
            "2. What the app needs to do",
            (
                "The app needs to load and clean the CSV, save and find records, filter and export "
                "them, show charts, support adding and changing records, and suggest related items. "
                "It also needs to be clear to use, reliable when data is invalid, and easy to change. "
                "The app also includes CSV export, activity logs, input checks, record changes, "
                "configuration settings, unit tests and a README. "
                "I used FastAPI, SQLAlchemy, Alembic and a dashboard made with HTML, CSS and "
                "JavaScript. Supabase PostgreSQL is the only database. Keeping the dashboard separate "
                "from the API means the page does not manage database tables itself. The API checks "
                "request values, and the CSV cleaner reports rows it cannot use. My improvement "
                "focus in this version is reliable data counts and clearer evidence for the algorithm: "
                "this version keeps item quantities separate from basket counts, includes items from "
                "single-item baskets in the graph, and exports cleaned data. A public version would "
                "also need user roles, limits on repeated requests and safer handling of shared data "
                "and keys. The project requirements came from the assessment scenario "
                "(University of Warwick, n.d.-c)."
            ),
        ),
        (
            "3. How I built the app",
            (
                "I split the code into parts with different jobs. DataLoader reads the CSV, DataCleaner "
                "checks and tidies each row, and DataExporter saves a cleaned CSV. SQLAlchemy models "
                "describe users, members, items, baskets and basket items. BasketRepository reads and "
                "changes database records, ActivityLogger writes event logs, and ItemCooccurrenceGraph "
                "counts item pairs and makes suggestions. FastAPI routes call the repository and "
                "analytics code. The browser calls those routes to show charts, filters and export "
                "controls. Figure A1 shows the request flow and schema. This keeps database work out "
                "of the page and makes the data cleaner "
                "and graph easier to test on their own. One part could be better: BasketRepository "
                "also has analytics queries. A separate analytics class would make these easier to "
                "change. I chose an API and a browser dashboard instead of a command-line menu because "
                "the charts and filters are easier to use on a page. The app rebuilds the item graph "
                "for each suggestion. This keeps results fresh after edits but repeats work. A larger "
                "app could save or update the graph. This is linked to the class work on object-oriented "
                "programming (Kayhani, 2026)."
            ),
        ),
        (
            "4. Cleaning the data and storing it",
            (
                f"I checked all {clean_result.source_rows:,} rows in the supplied dataset (Anon., n.d.). "
                f"The required fields were filled in, "
                f"and the dates were valid, from 1 January 2014 to 30 December 2015. There were "
                f"{clean_result.repeated_rows:,} extra rows for member, date and item combinations "
                f"that had appeared before. I count each repeat as another item and save it as a "
                f"quantity. The file cannot tell me whether a repeat is a duplicate or another unit "
                f"someone bought, so this is an assumption. I remove extra spaces and treat upper- "
                f"and lower-case item names as the same. The cleaner rejects blank fields, bad dates "
                f"and member numbers that are not positive integers. I convert dates to year-month-"
                f"day form and use the member number plus date as the basket ID. It rejected "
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
            ["users", "Primary key; unique username and email; password hash and active status."],
            ["members", "Primary key is member_number."],
            ["items", "Primary key is item_id; item_name is unique."],
            ["transactions", "Primary key is transaction_id; member_number is a foreign key; one row per member/date."],
            ["basket_items", "Foreign keys link a transaction and item; both IDs form the primary key; quantity must be positive."],
        ],
        main_text,
    )
    add_paragraph(
        document,
        "Foreign keys link related rows. The database has indexes for member, date and item searches, "
        "a unique member/date rule for baskets, and a check that quantity is positive. Migration 0001 "
        "can create a database or add the user table without deleting basket records. Reloading the "
        "CSV replaces its current data. Adding an item already in a basket increases its quantity; "
        "an update sets the quantity, and deleting the last item removes the empty basket. These "
        "operations cover create, read, update and delete (Croft, 2026b). Members and items are stored "
        "once, and basket_items links them to baskets. Its two-part key stops the same item being "
        "listed twice in one basket. The member/date rule can combine two visits on the same day. "
        "Dates use year-month-day text, so every part of the app must keep that format. All signed-in "
        "users share this dataset. The dashboard offers a few set, read-only SQL examples; users "
        "cannot enter their own SQL.",
        main_text,
    )
    sections_after_schema = [
        (
            "5. Data structures and steps",
            (
                "I used a graph to show which items appear in the same basket. Each item is a point, "
                "and a line connects two items bought together. The line's number is how many baskets "
                "they share. The graph saves only pairs that were seen in the data "
                f"({graph_edge_count:,} of {possible_graph_edges:,} possible pairs), instead of "
                "saving every possible pair. I use item sets, so buying two units of one item does "
                "not count as two item pairings. To suggest items, the app keeps the five most common "
                "partners and uses alphabetical order to break ties. For whole milk, the top results "
                f"are {', '.join(f'{name} ({count})' for name, count in example_recommendations)}. "
                f"The three items with the largest total pair counts are "
                f"{', '.join(f'{name} ({score})' for name, score in graph_hubs)}. This total counts "
                "all pairings, including repeat co-occurrences. The graph uses an adjacency list. "
                "Building it needs about O(Σ k²) pair checks, where k is each basket's item count, and "
                "it stores O(V + E) data for V items and E observed pairs. For suggestions, "
                "`heapq.nsmallest` keeps the top five partners, ordered by count and then name. With "
                "d partners and a requested top k, this takes O(d log k) time when k < d; it sorts "
                "the full list when k >= d. The SQL example in Appendix C counts pairs too, using "
                "a self-join and an ID order so each pair appears once. These methods do more work "
                "when baskets get larger. The API currently rebuilds the whole graph for each request, "
                "so that cost is repeated. The results show which items appeared together; they do not "
                "prove one item caused another purchase, and I did not train a machine-learning model. "
                "This uses ideas from class about graphs and algorithm size (Croft, 2026a)."
            ),
        ),
        (
            "6. Results and dashboard",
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
                f"The average basket has {mean_basket_size:.2f} item records. The dashboard has three "
                f"visuals: a bar chart of popular items, a line chart of monthly baskets and a bar "
                f"chart of basket sizes (Figure A2). The basket-size chart shows the first 12 size "
                f"groups, and the line chart shows the latest 12 months; the API can return the full "
                f"series. Figure A4 shows item pairs ranked by shared baskets. Users can filter by "
                f"member, item, date range or minimum basket size and export matching rows to CSV "
                f"(Figure A3). Figure A5 shows the form for managing records. The API also provides "
                f"daily counts and per-member basket and item totals."
            ),
        ),
        (
            "7. Testing, security and evaluation",
            (
                "Earlier checks caught two counting problems. Counting each cleaned line inflated "
                "basket totals, so I counted each member and date once. The graph omitted items from "
                "single-item baskets, so I added each item before counting pairs. This revision used "
                "unittest (Croft, 2026c; Python Software Foundation, n.d.). All 12 local tests and 12 "
                "integration tests passed (Figure A6 and Figure A7). Integration used an isolated PostgreSQL "
                "17.11 instance with synthetic records. Hosted Supabase connectivity remains unverified "
                "in this run. The integration tests cover sign-in, filters, CRUD, import, graph output "
                "and migrations. PostgreSQL initially rejected purchase creation because the lookup "
                "compared a text column with a date. Using the same ISO date string for lookup and "
                "insertion fixed the mismatch. The regression test adds the same item twice and checks "
                "the resulting quantity. Dependency deprecation warnings remain."
            ),
        ),
        (
            "8. Tools and AI use",
            (
                "I used FastAPI for the web service and authentication (FastAPI, n.d.-b), SQLAlchemy "
                "for the database (SQLAlchemy, n.d.-b), Alembic for migrations (Alembic, n.d.) "
                "and Supabase for PostgreSQL (Supabase, n.d.). The app "
                "also uses pwdlib for password hashing, PyJWT for login tokens and python-dotenv "
                "for local settings (python-dotenv, n.d.). A setup tool reads the database password "
                "without echoing it. The ignored .env holds credentials, and .env.example lists blank "
                "settings for setup. "
                "The dashboard uses HTML, CSS and JavaScript. Python tools handle CSV files, dates "
                "and logs. I used SQLAlchemy and PostgreSQL rather than a local SQLite database so "
                "the app can use the hosted Supabase database; this adds setup needs, including a "
                "database URL and a separate test database. My AI use is Level 3 (AI Collaboration) "
                "on the AI Assessment Scale (Perkins et al., 2024). ChatGPT/Codex and Copilot helped "
                "with design discussion, selected code "
                "and this report revision. I checked claims against the project and data during this "
                "revision, and I will review and edit the final text before submission. I am "
                "responsible for understanding the work and declaring how I used AI, as required by "
                "Warwick's guidance (University of Warwick, n.d.-b)."
            ),
        ),
        (
            "9. What I learned and what I would change",
            (
                "The tables fit this dataset because they store each member and item once and support "
                "the searches the app needs. The indexes help lookup, but do not remove the work of "
                "grouping rows or counting pairs. I have not benchmarked a larger dataset, so the "
                "complexity gives a warning, not a measured speed result. At higher volume, saving "
                "pair counts or updating them after each basket change could reduce repeated work. "
                "Sending exports in pages would also avoid loading up to 50,000 rows at once. The "
                "member/date rule may combine separate visits, and repeated rows may be duplicates "
                "or extra units. I would test a smoothed association score and evaluate it on later "
                "dates to address the baseline gap. The largest "
                "design trade-off is that all signed-in users can change one shared dataset. Password "
                "hashing and generic login errors help, but the app has no user roles, private data, "
                "password reset or rate limit. The local .env is not tracked by Git; a deployed app "
                "should keep keys in a managed secret store. Better receipt IDs, access rules and "
                "tested recommendations are useful next steps."
            ),
        ),
        (
            "10. Conclusion",
            (
                "I built an app to load, search and study the basket data. It uses Python, SQL, sign-in, "
                "charts and item suggestions. I also explained what the data cannot tell us. Before "
                "adding more analysis, I would improve the visit details and control who can change "
                "the data."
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
                    "details, then confirms the basket summary stays unchanged (Figure A8).",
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
                    f"I grouped baskets by member, shuffled the member IDs with seed {SEED} and split "
                    f"them into {FOLDS} folds. Each fold rebuilt the graph and the basket-frequency "
                    "baseline on the other nine folds, keeping each member entirely in one partition "
                    "(scikit-learn developers, n.d.). Each distinct item in a held-out basket was "
                    "used in turn as the known item. Baskets with fewer than two distinct items were "
                    "excluded from scoring. Hit@5 measures how often a top-five suggestion matches "
                    "any of the remaining items. The baseline recommends the most frequent training "
                    "items, excluding the known item. "
                    f"Across {sum(fold.queries for fold in folds):,} queries, the mean fold Hit@5 "
                    f"was {graph_mean:.2%} for the graph and {baseline_mean:.2%} for popularity. "
                    f"The graph outperformed popularity in {graph_wins} of {FOLDS} folds (Appendix B). "
                    "The graph supports item-pair exploration, while these results favour popularity "
                    "for this recommendation task. The split tests transfer to held-out members on "
                    "these data. It leaves future-period performance open.",
                ),
            ]
            for subheading, detail in validation_sections:
                document.add_heading(subheading, level=2)
                main_text.append(subheading)
                add_paragraph(document, detail, main_text)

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
            "Kayhani, A. (2026) ‘Classes and Object-oriented Programming’ [Lecture slides]. "
            "WM9QF-15 Programming for Artificial Intelligence, Week 2. University of Warwick.",
            "Classes and Object-oriented Programming",
        ),
        (
            "Perkins, M., Furze, L., Roe, J. & MacVaugh, J. (2024) ‘The Artificial Intelligence "
            "Assessment Scale (AIAS): A framework for ethical integration of generative AI in "
            "educational assessment’, Journal of University Teaching and Learning Practice, "
            "21(6). Available from: https://doi.org/10.53761/q3azde36 "
            "(Accessed: 9 December 2026).",
            "Journal of University Teaching and Learning Practice",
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
            "Supabase (n.d.) ‘Database’. Supabase Documentation. Available from: "
            "https://supabase.com/docs/guides/database/overview (Accessed: 9 December 2026).",
            "Database",
        ),
        (
            "University of Warwick (n.d.-a) ‘Activity 1: File Handling, Exception Handling and "
            "Advanced Structures’ [Class activity]. WM9QF-15 Programming for Artificial "
            "Intelligence, Week 2. Course material.",
            "Activity 1: File Handling, Exception Handling and Advanced Structures",
        ),
        (
            "University of Warwick (n.d.-b) ‘Artificial Intelligence and Academic Integrity’. "
            "Available from: https://warwick.ac.uk/students/academic-essentials/academic-integrity/"
            "artificial-intelligence/ (Accessed: 9 December 2026).",
            "Artificial Intelligence and Academic Integrity",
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
    ]
    for reference, italic_title in references:
        add_reference(document, reference, italic_title)

    document.add_page_break()
    document.add_heading("Appendix A. Figures and test evidence", level=1)
    figures = [
        ("architecture_schema.png", "Figure A1. Application architecture and relational schema."),
        ("dashboard.png", "Figure A2. Overview dashboard with item, monthly and basket-size charts."),
        ("filters.png", "Figure A3. Record filters and CSV export."),
        ("relationships.png", "Figure A4. Co-purchase rankings and item suggestions."),
        ("management.png", "Figure A5. Basket record management form."),
        ("unit_tests.png", "Figure A6. Output from 12 passing local tests."),
        ("integration_tests.png", "Figure A7. Output from 12 passing PostgreSQL integration tests."),
        ("http_validation.png", "Figure A8. HTTP error responses and unchanged basket summary."),
        ("sql_parameter_binding.png", "Figure A9. PostgreSQL parameter binding and query allowlisting."),
    ]
    for index, (filename, caption) in enumerate(figures):
        if index in {2, 4, 6, 8}:
            document.add_page_break()
        add_figure(document, filename, caption)

    document.add_page_break()
    document.add_heading("Appendix B. Ten-fold evaluation results", level=1)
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
    document.add_heading("Appendix C. SQL example and rubric mapping", level=1)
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
        ["LO1", "Modular design and graph algorithm", "Sections 3 and 5, Figure A1"],
        ["LO2", "Pipeline, interface and testing", "Sections 4, 6 and 7, Figures A2–A8"],
        ["LO3", "Relational storage and safe SQL", "Sections 4 and 7.2, Figure A9 and Appendix C.1"],
        ["Report", "Results, evaluation and reflection", "Sections 6–10 and Appendix B"],
    ]
    add_table(document, ["Area", "Evidence", "Location"], rubric_rows, [])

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
