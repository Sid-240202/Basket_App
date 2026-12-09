import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev

from docx import Document as create_document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.document import Document as DocumentType
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Mm, Pt, RGBColor
from docx.text.paragraph import Paragraph

from basket_app.analytics import ItemCooccurrenceGraph
from basket_app.pipeline import DataCleaner, DataLoader
from validate_recommendations import FOLDS, SEED, evaluate


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_CSV = PROJECT_ROOT / "data" / "Supermarket_dataset_PAI.csv"
OUTPUT_PATH = PROJECT_ROOT / "submission" / "PAI_Basket_Analytics_Report.docx"
GITHUB_REPOSITORY_URL = "https://github.com/Sid-240202/Basket_App"
INK = RGBColor(32, 45, 45)
GREEN = RGBColor(29, 78, 68)
MUTED = RGBColor(70, 88, 86)
MAX_MAIN_WORDS = 2800
PAIR_QUERY = (
    "SELECT LEAST(i1.item_name, i2.item_name) AS item_a,\n"
    "       GREATEST(i1.item_name, i2.item_name) AS item_b,\n"
    "       COUNT(DISTINCT b1.transaction_id) AS baskets_together\n"
    "FROM basket_items AS b1\n"
    "JOIN basket_items AS b2\n"
    "    ON b1.transaction_id = b2.transaction_id\n"
    "   AND b1.item_id < b2.item_id\n"
    "JOIN items AS i1 ON i1.item_id = b1.item_id\n"
    "JOIN items AS i2 ON i2.item_id = b2.item_id\n"
    "GROUP BY i1.item_id, i2.item_id\n"
    "ORDER BY baskets_together DESC, item_a, item_b\n"
    "LIMIT 1;"
)


def add_paragraph(document: DocumentType, text: str, main_text: list[str]) -> Paragraph:
    paragraph = document.add_paragraph(text)
    main_text.append(text)
    return paragraph


def add_table(
    document: DocumentType, headers: list[str], rows: list[list[str]], main_text: list[str]
) -> None:
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Light Shading Accent 1"
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for cell, text in zip(table.rows[0].cells, headers):
        cell.text = text
    for row in rows:
        cells = table.add_row().cells
        for cell, text in zip(cells, row):
            cell.text = text
    for row in table.rows:
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(3)
                paragraph.paragraph_format.line_spacing = 1.05
                for run in paragraph.runs:
                    run.font.size = Pt(10.5)
    main_text.extend(headers)
    main_text.extend(cell for row in rows for cell in row)


def add_figure(document: DocumentType, filename: str, caption: str, *, new_page: bool) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.page_break_before = new_page
    paragraph.paragraph_format.space_after = Pt(2)
    paragraph.paragraph_format.line_spacing = 1
    path = PROJECT_ROOT / "screenshots" / filename
    picture = paragraph.add_run().add_picture(str(path), width=Mm(170))
    height_limit = Mm(125 if filename == "integration_tests.png" else 115)
    if picture.height > height_limit:
        picture.width = int(picture.width * (height_limit / picture.height))
        picture.height = height_limit
    picture._inline.docPr.set("descr", caption)
    label = document.add_paragraph(caption, style="Caption")
    label.alignment = WD_ALIGN_PARAGRAPH.CENTER


def add_reference(document: DocumentType, text: str, italic_title: str | None = None) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.left_indent = Inches(0.3)
    paragraph.paragraph_format.first_line_indent = Inches(-0.3)
    paragraph.paragraph_format.space_after = Pt(4)
    paragraph.paragraph_format.keep_together = True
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
    pair_counts: Counter[tuple[str, str]] = Counter()
    for row in clean_result.items:
        popular_counts[row.item_name] += row.quantity
        basket_key = (row.member_number, row.purchase_date)
        basket_members[basket_key].add(row.item_name)
        basket_sizes[basket_key] += row.quantity
    daily_baskets: Counter[str] = Counter(purchase_date for _, purchase_date in basket_members)
    for names in basket_members.values():
        for left, right in combinations(sorted(names), 2):
            pair_counts[left, right] += 1
    item_graph = ItemCooccurrenceGraph(list(basket_members.values()))
    (milk_partner, milk_pair_count), = item_graph.recommend("whole milk", 1)
    graph_edge_count = sum(len(edges) for edges in item_graph.adjacency.values()) // 2
    possible_graph_edges = summary["items"] * (summary["items"] - 1) // 2
    most_popular_name, most_popular_count = sorted(
        popular_counts.items(), key=lambda pair: (-pair[1], pair[0])
    )[0]
    least_popular_count = min(popular_counts.values())
    least_popular_names = sorted(name for name, count in popular_counts.items() if count == least_popular_count)
    least_popular_label = (
        " and ".join(least_popular_names)
        if len(least_popular_names) <= 2
        else ", ".join(least_popular_names[:-1]) + f", and {least_popular_names[-1]}"
    )
    busiest_day, busiest_day_baskets = sorted(
        daily_baskets.items(), key=lambda pair: (-pair[1], pair[0])
    )[0]
    busiest_date = date.fromisoformat(busiest_day)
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
    baseline_wins = sum(fold.baseline_rate > fold.graph_rate for fold in folds)
    baseline_lead = f"all {FOLDS}" if baseline_wins == FOLDS else f"{baseline_wins} of {FOLDS}"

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
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.top_margin = section.bottom_margin = Mm(17)
    section.left_margin = section.right_margin = Mm(20)

    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(11)
    normal.font.color.rgb = INK
    normal.paragraph_format.line_spacing = 1.12
    normal.paragraph_format.space_after = Pt(6)
    for level, size in ((1, 16), (2, 12)):
        style = document.styles[f"Heading {level}"]
        style.font.name = "Arial"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = GREEN
        style.paragraph_format.space_before = Pt(12 if level == 1 else 8)
        style.paragraph_format.space_after = Pt(4)
    caption = document.styles["Caption"]
    caption.font.name = "Arial"
    caption.font.size = Pt(10)
    caption.font.italic = False
    caption.font.color.rgb = MUTED
    caption.paragraph_format.space_before = Pt(1)
    caption.paragraph_format.space_after = Pt(8)

    main_text: list[str] = []
    title = document.add_paragraph()
    title.paragraph_format.space_after = Pt(5)
    run = title.add_run("Basketly")
    run.bold = True
    run.font.size = Pt(32)
    run.font.color.rgb = GREEN
    main_text.append(run.text)
    subtitle = document.add_paragraph("Supermarket Basket Analytics")
    subtitle.runs[0].font.size = Pt(18)
    main_text.append(subtitle.text)
    for text in (
        "WM9QF-15 Programming for Artificial Intelligence",
        "Individual reflective report · 14 December 2026",
    ):
        paragraph = document.add_paragraph(text)
        main_text.append(text)
    repository = document.add_paragraph("GitHub repository ")
    link = OxmlElement("w:hyperlink")
    relation = repository.part.relate_to(GITHUB_REPOSITORY_URL, RT.HYPERLINK, is_external=True)
    link.set(qn("r:id"), relation)
    link.set(qn("w:history"), "1")
    link_run = repository.add_run(GITHUB_REPOSITORY_URL)
    link_run.font.color.rgb = GREEN
    link_run.underline = True
    link.append(link_run._r)
    repository._p.append(link)
    main_text.append(f"GitHub repository {GITHUB_REPOSITORY_URL}")
    word_count_paragraph = document.add_paragraph("Main report word count: calculating…")
    word_count_paragraph.paragraph_format.space_after = Pt(10)

    document.add_heading("Summary", level=1)
    main_text.append("Summary")
    add_paragraph(
        document,
        f"Basketly helps supermarket teams see which products sell most often, when shopping activity "
        f"changes and which products shoppers buy together. The supplied records cover "
        f"{summary['records']:,} units across {summary['baskets']:,} observed baskets and "
        f"{summary['items']:,} products purchased by {summary['members']:,} members (Anon., n.d.). "
        f"Staff can use the dashboard to investigate changes "
        f"in demand, shortlist products for a joint display and export the records behind a finding.",
        main_text,
    )
    add_paragraph(
        document,
        f"The popularity baseline averaged {baseline_mean:.2%} Hit@5, compared with {graph_mean:.2%} "
        f"for the product graph. Hit@5 checks whether one of five suggestions matched another item in "
        f"the basket. Popularity led in {baseline_lead} tests on separate groups of shoppers. Staples "
        "such as whole milk appear in many baskets, so high pair counts can reflect everyday popularity. "
        "The results favour popularity for a recommendation pilot and pair counts for investigating "
        "possible merchandising trials.",
        main_text,
    )

    sections = [
        (
            "1. Project Overview",
            (
                "Basketly implements the Supermarket Basket Data Management and AI-Ready Analytics System "
                "for staff who need to investigate purchasing behaviour. It brings member numbers, purchase "
                "dates and product names into a dashboard where a category manager can see how often a product "
                "was bought and which other products appeared in the same baskets. Analysts can then export "
                "the underlying records for a stock or merchandising review. Because the records cover 2014 "
                "and 2015, the dashboard describes purchasing during that period."
            ),
        ),
        (
            "2. Requirement Analysis",
            (
                "The workflow starts with importing and checking purchase records, then gives staff a way to "
                "explore trends, narrow the results and export the evidence behind their decisions. The brief "
                "also calls for database storage, controlled record changes and an algorithm to identify related "
                "products (University of Warwick, n.d.-c). To protect the shared dataset, analysts can explore "
                "and export it while administrators can also correct records and manage permissions. Returning "
                "one page of results at a time keeps large searches manageable in the browser."
            ),
        ),
        (
            "3. Software Design and Implementation",
            (
                "The application separates file handling, validation, persistence, analysis and access control "
                "(Kayhani, 2026). On import, DataLoader checks that the three required columns exist and reads "
                "the rows. DataCleaner checks member numbers and dates, normalises product names, and returns "
                "cleaned basket lines with counts of rejected and repeated rows. DataExporter writes those "
                "lines to CSV. Because cleaning and export operate on their inputs independently of the web "
                "server, the same classes can be tested with a small file or used from the command line."
            ),
            (
                "BasketRepository follows the repository pattern. It takes a database session and exposes "
                "operations such as replacing the dataset, filtering records and changing quantities. This "
                "keeps SQLAlchemy queries out of the browser and keeps storage details behind methods the API "
                "can call. UserRepository handles account lookups and changes. ItemCooccurrenceGraph encapsulates "
                "how product pairs are counted and ranked. The recommendation route calls its ranking method, "
                "so the underlying representation can change without changing what the dashboard receives."
            ),
            (
                "FastAPI receives requests from the browser and passes validated inputs to the relevant class "
                "(Figure A1 and Figure A14). ActivityLogger records operational events, while TaskService "
                "checks list permissions before staff can assign follow-up work or comment (Figure A16 and "
                "Figure A17). Appendix D maps the source files and Appendix E lists permissions. "
                "Separating BasketRepository's write operations from reporting queries would make future "
                "analytics changes easier to test in isolation."
            ),
        ),
        (
            "4. Dataset Preparation and Database Design",
            (
                f"Each observed basket represents a member's purchases on one date. Two visits by the same "
                f"member on the same day therefore appear as one basket. The app tidies product names, checks "
                f"dates and member numbers, and shows how many rows failed those checks. The supplied file "
                f"had {clean_result.rejected_rows:,} rejected rows. The app treated "
                f"{clean_result.repeated_rows:,} repeat entries as additional units because the source gives "
                f"no way to distinguish an extra purchase from an accidental duplicate. Counting each "
                f"product type only once per basket would lower the average from {mean_basket_size:.2f} "
                f"units to {mean_distinct_items:.2f} distinct products and change the size of "
                f"{baskets_with_repeats:,} baskets. That matters for stock analysis, while product pair counts "
                f"use each product type once per basket."
            ),
            (
                "The database distinguishes units purchased from baskets containing a product "
                "(Croft, 2026b). Figure A13 shows the purchase and account tables. Figure A18 shows "
                "the collaboration tables. The hosted upgrade preserved the existing row counts."
            ),
            (
                "In PostgreSQL, members.member_number, items.item_id and transactions.transaction_id are "
                "primary keys. A primary key identifies one row. The foreign key transactions.member_number "
                "links a basket to its member, and the unique pair (member_number, purchase_date) enforces "
                "one recorded basket per member per day. The composite primary key "
                "(transaction_id, item_id) in basket_items links each line back to transactions and items "
                "through two foreign keys. It prevents the same product from being stored on multiple lines "
                "in one basket. A check constraint keeps quantity positive."
            ),
            (
                "Separate indexes on transactions.member_number and transactions.purchase_date support member "
                "and date filters. An index on basket_items.item_id supports item joins. The users table uses "
                "id as its primary key and enforces unique usernames and emails. account_audit_events refers "
                "to users for moderation history, and private_datasets uses user_id as both its key and "
                "its link to the owner. Collaboration has separate tables for lists, their members, tasks "
                "and comments, so these records stay outside the purchase analysis."
            ),
        ),
        (
            "5. Data Structures and Algorithms",
            (
                "Basketly builds a product relationship map called a graph. Each product appears once, "
                "and each connection counts the baskets containing both products. This gives staff a "
                "clear reason why a pair ranks highly."
            ),
            (
                f"The adjacency list maps each product to a dictionary of its neighbours and shared-basket "
                f"counts. It stores {graph_edge_count:,} of {possible_graph_edges:,} possible connections. "
                f"Take a basket containing whole milk, {milk_partner} and rolls/buns. The algorithm "
                "increments the milk–vegetables, milk–rolls and vegetables–rolls connections by one each. "
                f"Across the dataset, whole milk and {milk_partner} share {milk_pair_count:,} baskets. "
                "The query in Section 4 independently reproduces that pair. The recommendation method "
                "ranks these neighbours by decreasing count and uses alphabetical order to break ties."
            ),
            (
                "With R input lines and k distinct products in a basket, the build scans the input and "
                "enumerates k(k−1)/2 pairs per basket. With fixed-cost product comparisons, build time "
                "is O(R + Σk²), summing across baskets. The graph occupies O(V + E) space for V products "
                "and E observed pairs. This is the graph's storage cost. The source rows and grouped baskets "
                "also take memory during construction (Croft, 2026a)."
            ),
            (
                "For k suggestions from d neighbours, heapq.nsmallest selects the smallest ranking keys "
                "in O(d log(k+1)) time when k < d. The key is the negative pair count followed by the product "
                "name, so a smaller key means a stronger suggestion. The bounded heap keeps the worst of "
                "the current top k at its root so the algorithm can replace it when a better partner appears. "
                "If all neighbours are requested, Python sorts the full list in O(d log d) time. Rebuilding "
                "the graph after reading updated records keeps the results current, at the cost of recomputing "
                "pair counts on later requests."
            ),
        ),
        (
            "6. Analytics, Visualisation, and AI Relevance",
            (
                f"The dashboard shows demand by product, activity by month and the distribution of basket "
                f"sizes (Figure A2). {most_popular_name.capitalize()} led the supplied data with "
                f"{most_popular_count:,} units. The busiest recorded date, "
                f"{busiest_date.day} {busiest_date:%B %Y}, had "
                f"{busiest_day_baskets:,} observed baskets. Staff can use the charts to flag months or "
                f"products that deserve a closer look, then filter by member, product, date or basket size "
                f"and export matching records (Figure A3). The charts follow accessible labelling "
                "guidance (Government Analysis Function, n.d.). The in-app guide explains the measures "
                "and how to interpret them (Figure A12)."
            ),
            (
                f"The least frequently purchased items were {least_popular_label}, with "
                f"{least_popular_count:,} recorded unit each. Staff can select Least purchased to see "
                "this end of the ranking. With only one recorded purchase per item, "
                "any pair involving one of these products rests on at most one basket. That gives the "
                "recommendation graph little evidence that such a pairing will recur."
            ),
            (
                f"{pair_left.capitalize()} and {pair_right} were the most frequently recorded pair, appearing "
                f"together in {pair_baskets:,} baskets (Figure A4). {pair_left.capitalize()} appeared in "
                f"{pair_share_given_right:.1%} of baskets containing {pair_right}, close to the "
                f"{pair_left_share:.1%} share across all baskets. This suggests the high count reflects "
                "everyday popularity. A merchandising team could shortlist the pair for a small trial "
                "and measure the result before committing to a wider promotion."
            ),
            (
                f"For recommendations, the popularity baseline averaged {baseline_mean:.2%} Hit@5 against "
                f"{graph_mean:.2%} for the graph and led in {baseline_lead} member-grouped folds. The result "
                "is consistent with staples such as whole milk generating large numbers of co-purchases "
                "because they appear in many baskets. Pair counts measure how often items appear together. "
                "Lift would help distinguish a stronger-than-expected association from general popularity. "
                "Section 7.3 explains how the two recommendation methods were tested."
            ),
            (
                "The normalised PostgreSQL schema and data/cleaned_basket_items.csv provide one consistent "
                "product line per member and date, with quantities available for analysis. A downstream "
                "pipeline could group lines into baskets for Apriori or FP-Growth, then rank association "
                "rules by support, confidence and lift (Apache Software Foundation, n.d.-b). The same data "
                "could form a member–product matrix of counts or presence flags for collaborative filtering "
                "(Apache Software Foundation, n.d.-a). The weighted product graph could also supply edges "
                "for experiments with graph embeddings, which represent products as numerical features."
            ),
            (
                "For customer segmentation, an analyst could derive days since last recorded purchase, "
                "number of baskets, typical basket size and product mix. These support a recency and "
                "frequency analysis. A full recency–frequency–monetary (RFM) model would need prices or "
                "spend data. An intelligent dashboard could flag changes in these measures for staff to "
                "review. Such experiments should divide members or time periods before building features "
                "so evaluation data cannot inform the trained model."
            ),
        ),
        (
            "7. Testing and Debugging",
            (
                "All 38 tests passed in five runs, including 12 local tests and 26 tests against a separate "
                "database (Figure A6 and Figure A7). Browser checks covered importing data, using the "
                "dashboard, editing records, uploading private files and applying team roles. Early checks "
                "caught an inflated basket count and a mismatch that prevented staff from adding purchases. "
                "The revised count uses each member and date once, and the edit workflow uses the same "
                "date format when it looks up and saves a record. Appendix C describes the test evidence."
            ),
        ),
    ]
    for heading, *paragraphs in sections:
        document.add_heading(heading, level=1)
        main_text.append(heading)
        for paragraph in paragraphs:
            add_paragraph(document, paragraph, main_text)
        if heading.startswith("4."):
            example = "SQL example. Most frequently co-purchased products"
            document.add_heading(example, level=2)
            main_text.append(example)
            for sql_line in PAIR_QUERY.splitlines():
                query_line = add_paragraph(document, sql_line, main_text)
                layout = query_line.paragraph_format
                layout.left_indent = Mm(4)
                layout.space_after = Pt(1)
                layout.line_spacing = Pt(11)
                layout.keep_with_next = True
                query_line.runs[0].font.name = "Courier New"
                query_line.runs[0].font.size = Pt(9)
            add_table(
                document, ["item_a", "item_b", "baskets_together"],
                [[pair_left, pair_right, str(pair_baskets)]], main_text,
            )
            add_paragraph(
                document,
                "The query joins basket lines from the same transaction. The item ID comparison counts "
                "each product pair once per basket. Counting distinct transactions means the result is "
                "the number of baskets containing both products, even when a shopper bought multiple units.",
                main_text,
            )

    validation_sections = [
        (
            "7.1 Handling mistakes and service errors",
            "Invalid dates, missing files and records that cannot be found produce a clear message. "
            "The checks also confirm that a rejected request leaves basket totals intact (Figure A8). "
            "If a database request fails, users receive a reference they can pass to support. Appendix C "
            "records the status codes and the information available to developers.",
        ),
        (
            "7.2 Protecting purchase records and access",
            "The app keeps typed product names and filter values separate from database commands "
            "(Figure A9). Administrators can correct shared records "
            "(Figure A5), block accounts and review important changes (Figure A10). Users confirm their "
            "current password before changing it (Figure A11). A password change, blocked account or role "
            "change ends the old session. Analysts and administrators can upload and review their own "
            "private data files (Figure A15).",
        ),
        (
            "7.3 Comparing recommendations",
            f"The test gave each method a product from a real basket and checked whether one of its five "
            f"suggestions matched another product in that basket. The test held shoppers' data apart so "
            f"both methods were assessed on shoppers they had not seen. Across {FOLDS} rounds, the "
            f"popular-products list matched {baseline_mean:.2%} of the time, compared with {graph_mean:.2%} "
            f"for the product-pair method. The baseline led in {baseline_lead} folds, with a mean advantage of "
            f"{((baseline_mean - graph_mean) * 100):.2f} percentage points. Frequent staples such as whole "
            "milk can dominate raw pair counts. The test compared ranking methods without isolating the "
            "effect of any individual staple. A separate five-round check reached the same conclusion. "
            "Appendix B shows the results for each round.",
        ),
    ]
    for subheading, detail in validation_sections:
        document.add_heading(subheading, level=2)
        main_text.append(subheading)
        add_paragraph(document, detail, main_text)

    closing_sections = [
        (
            "8. External Tools, Libraries, and AI Use",
            "FastAPI serves the dashboard and runs the Python code that checks purchase records and builds "
            "recommendations. SQLAlchemy manages database access, and Alembic applies the schema revisions "
            "documented in the README, including revision 0004 for team tasks. Supabase hosts PostgreSQL, "
            "so the project can test its queries and migrations against the same database system in an "
            "isolated environment. The trade-off is that the web service and its database connection "
            "must both be configured. Appendix C explains the supporting libraries in more detail.",
        ),
        (
            "8.1 AI-use disclosure",
            "OpenAI Codex assisted with report drafting and revision, reference checks, the evaluation "
            "script, integration tests, the date fix, account controls, shared task design and code, "
            "and capturing evidence. An earlier project disclosure records GitHub Copilot assistance "
            "with design and selected code. The coursework brief requires critical review of AI-assisted "
            "work (University of Warwick, n.d.-e). Warwick also requires disclosure through the "
            "submission procedure (University of Warwick, n.d.-b).",
        ),
        (
            "9. Critical Reflection and Future Improvements",
            "The strongest immediate use is reviewing historical demand and identifying questions for "
            "store teams. The data has no prices, stock levels or receipt identifiers. The dashboard "
            "therefore measures recorded units and member-day baskets. It cannot be used to estimate "
            "revenue, identify stockouts or reliably separate two visits on the same day. Adding receipt "
            "identifiers would improve basket counts. Price and stock records would support more useful "
            "commercial decisions.",
            "For a recommendation pilot, start with product popularity, then compare alternatives using "
            "more recent dates and report results separately for common and rare items. Test whether "
            "customers act on the suggestions before investing in a more complex method. Administrator "
            "review of team tasks supports oversight. A wider rollout should define which staff can "
            "review conversations and how long comments are kept.",
        ),
        (
            "10. Conclusion",
            "Basketly makes historical purchase patterns easier to explore and verify. It gives staff a way "
            "to follow up on product demand and pairings, with controls over who can change shared records. "
            "The evaluation supports popularity as the starting point for recommendations and product "
            "pairings as a tool for choosing what to investigate next.",
        ),
    ]
    for heading, *paragraphs in closing_sections:
        document.add_heading(heading, level=2 if heading.startswith("8.1") else 1)
        main_text.append(heading)
        for paragraph in paragraphs:
            add_paragraph(document, paragraph, main_text)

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
            "Apache Software Foundation (n.d.-a) ‘Collaborative Filtering’. Apache Spark documentation. "
            "Available from: https://spark.apache.org/docs/latest/ml-collaborative-filtering.html "
            "(Accessed: 9 December 2026).",
            "Collaborative Filtering",
        ),
        (
            "Apache Software Foundation (n.d.-b) ‘Frequent Pattern Mining’. Apache Spark documentation. "
            "Available from: https://spark.apache.org/docs/latest/ml-frequent-pattern-mining.html "
            "(Accessed: 9 December 2026).",
            "Frequent Pattern Mining",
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
        "The dashboard examples use the supplied purchase data. The account, private dataset "
        "and team-task examples use test profiles and records."
    )
    figures = [
        ("architecture_schema.png", "Figure A1. How the dashboard, purchase checks and database work together."),
        ("dashboard.png", "Figure A2. Product demand, monthly shopping activity and basket sizes."),
        ("filters.png", "Figure A3. Finding and exporting the purchase records behind a result."),
        ("relationships.png", "Figure A4. Products bought together and suggestions for the selected product."),
        ("management.png", "Figure A5. Administrator controls for correcting shared basket records."),
        ("unit_tests.png", "Figure A6. Output from 12 passing local tests."),
        ("integration_tests.png", "Figure A7. Output from 26 passing PostgreSQL integration tests."),
        ("http_validation.png", "Figure A8. Invalid requests show errors and leave basket totals intact."),
        ("sql_parameter_binding.png", "Figure A9. Checks that typed values cannot act as database commands."),
        ("admin_accounts.png", "Figure A10. Managing account access and checking the history of changes."),
        ("account_settings.png", "Figure A11. Viewing an account profile and changing its password."),
        ("user_guide.png", "Figure A12. In-app guidance on interpreting basket results."),
        ("database_schema.png", "Figure A13. How the database links basket, product and account records."),
        ("program_flow.png", "Figure A14. From signing in to viewing or changing records."),
        ("private_dataset.png", "Figure A15. Uploading, checking and exporting a private purchase file."),
        ("team_tasks.png", "Figure A16. Assigning work and sharing a task list with viewers and editors."),
        ("task_thread.png", "Figure A17. A team discussion with mentions and administrator feedback."),
        ("collaboration_schema.png", "Figure A18. How the database links task lists, members, assignments and comments."),
    ]
    for index, (filename, caption) in enumerate(figures):
        add_figure(document, filename, caption, new_page=index > 0 and index % 2 == 0)

    document.add_page_break()
    document.add_heading("Appendix B. Recommendation evaluation", level=1)
    document.add_heading("B.1 Ten-fold evaluation", level=2)
    document.add_paragraph(
        f"Each row is one round of testing. Member IDs were shuffled with seed {SEED} and each member "
        "appears in one test fold only (scikit-learn developers, n.d.). Both methods were rebuilt on "
        "the other nine folds for each round. Each item in a held-out basket was used in turn as the "
        "known item. Baskets with only one distinct product were excluded. Hit@5 is the share of "
        "queries with at least one correct suggestion in the first five positions."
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
        f"SD {stdev(baseline_rates) * 100:.2f}. Popularity led in {baseline_lead} folds. "
        f"The evaluation scored {sum(fold.eligible_baskets for fold in folds):,} baskets and "
        f"{sum(fold.queries for fold in folds):,} queries."
    )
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

    document.add_heading("Appendix C. SQL and implementation evidence", level=1)
    document.add_heading("C.1 Reproducing the purchase-pair query", level=2)
    document.add_paragraph(
        "Apply the migrations and use Load sample dataset before running the read-only query in "
        "Section 4. The query compares two product lines within the same transaction and counts distinct "
        "basket IDs. Its output can be compared with the first row in Item relationships (Figure A4)."
    )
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
    document.add_paragraph(
        "Automated checks used unittest and the course testing approach (Python Software Foundation, n.d.) "
        "(Croft, 2026c). Earlier tests found that the graph omitted products that appeared only in "
        "single-item baskets. It now creates nodes before counting pairs. The edit form now keeps its "
        "reference across the save request so it can reset and refresh after a successful write. "
        "Dependency deprecation warnings remained."
    )
    document.add_heading("C.5 Implementation and data integrity", level=2)
    document.add_paragraph(
        "DataLoader reads the source, DataCleaner validates and groups rows, and DataExporter writes "
        "the cleaned CSV (University of Warwick, n.d.-a). BasketRepository uses SQLAlchemy models for "
        "storage (SQLAlchemy, n.d.-b). The basket_items composite key ties each item to a transaction "
        "and prevents duplicate lines. Quantity stays positive. Adding the same product increases "
        "quantity, updating replaces it, and removing the last line removes the empty basket."
    )
    document.add_paragraph(
        "Alembic versions schema updates (Alembic, n.d.). Revision 0001 creates or adopts the basket "
        "tables. Revision 0002 adds account roles and row-level security, 0003 adds private datasets, "
        "and 0004 adds team lists, memberships, tasks and comments. The private dataset table uses the "
        "owner ID as its key and stores cleaned rows as JSONB. The server connects through the "
        "database owner and enforces dataset ownership in its queries (Supabase, n.d.-d). "
        "Team task changes and membership changes lock the same list row so removing a member clears "
        "assignments in the same transaction."
    )
    document.add_heading("C.6 Error handling and permissions", level=2)
    document.add_paragraph(
        "FastAPI and Pydantic validate request types, dates, positive counts and item-name length "
        "(FastAPI, n.d.-a) (Pydantic, n.d.). A reversed date range returns HTTP 422, a missing source CSV "
        "returns 400, a missing item returns 404, and invalid credentials return 401. Database failures "
        "return a reference linked to the failing route and available SQLSTATE in the server log."
    )
    document.add_paragraph(
        "To prevent SQL injection, SQLAlchemy binds values separately from SQL syntax (SQLAlchemy, n.d.-a). The example query "
        "route accepts only predefined SELECT statements. Figure A9 shows an apostrophe in an item name "
        "remaining a bound value, an unknown query returning 404 and the basket totals staying intact."
    )
    document.add_paragraph(
        "FastAPI uses signed JWTs with a 30-minute lifetime and checks the current role on protected "
        "requests (FastAPI, n.d.-b) (OWASP, n.d.-a). A stored session version invalidates earlier tokens "
        "after a password or role change or an account block (OWASP, n.d.-c). Passwords use Argon2id "
        "hashing. The account history records moderation actions, known-account sign-in failures "
        "and shared basket-item deletions (OWASP, n.d.-b). Role-specific views draw on the earlier "
        "booking project (Group Project Team, 2026). Private file uploads are limited to 2 MiB and "
        "validated before replacing saved records (OWASP, n.d.-d)."
    )
    document.add_heading("C.7 Technology choices", level=2)
    document.add_paragraph(
        "Supabase hosts PostgreSQL (Supabase, n.d.-b). Its managed Auth and Data REST API are "
        "available alternatives (Supabase, n.d.-a) (Supabase, n.d.-c). Basketly uses FastAPI to keep "
        "authentication, CSV validation and graph ranking in Python. The python-dotenv package loads "
        "local settings, including the connection string (python-dotenv, n.d.). Configuration files "
        "committed to Git contain empty settings. The demo accounts admin and user illustrate "
        "administrator and analyst access."
    )

    document.add_heading("Appendix D. Project file management", level=1)
    add_table(
        document,
        ["Area", "Files and folders", "Purpose"],
        [
            ["Setup and startup", "README.md, requirements.txt, .env.example, main.py, basket_app/main.py",
             "Install dependencies, configure the environment, and start FastAPI. The root entry point exposes the app."],
            ["Dashboard", "frontend/index.html, frontend/static/",
             "Page structure, styles and browser code. The dashboard calls the FastAPI routes."],
            ["API and accounts", "basket_app/ contains api.py, auth.py, personal_data.py, schemas.py, security.py and admin_setup.py",
             "Analytics, shared baskets and private datasets, validation, passwords, sessions and administrator setup."],
            ["Team tasks", "basket_app/tasks.py, basket_app/task_service.py, frontend/static/tasks.js",
             "Task routes, list permissions, assignment and comments."],
            ["Database", "basket_app/ contains database.py, models.py and repositories.py. See migrations/ and alembic.ini",
             "Database sessions, relational models, queries and versioned schema changes."],
            ["Cleaning and ranking", "basket_app/pipeline.py, basket_app/analytics.py, export_cleaned_data.py",
             "Validate and group basket lines, export the cleaned CSV and rank co-purchased items."],
            ["Inputs and evaluation", "data/ contains the input, cleaned export and fold results. See validate_recommendations.py",
             "Keep the supplied CSV as the input. The export and evaluation scripts regenerate the derived files."],
            ["Verification", "tests/, screenshots/, docs/architecture.svg",
             "Test cases, captured results and the diagrams embedded in the report."],
            ["Report source", "generate_report.py",
             "Generate the local Word report from the tracked figures and results."],
        ],
        [],
    )
    document.add_paragraph(
        "Git tracks source files, migration revisions, coursework data and report evidence. "
        "The local .env holds credentials, .venv contains installed dependencies, and data/activity.log "
        "records runtime events. Git excludes these local files and the submission folder."
    )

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
    OUTPUT_PATH.parent.mkdir(exist_ok=True)
    document.save(str(OUTPUT_PATH))
    return word_count


if __name__ == "__main__":
    print(f"Created {OUTPUT_PATH} ({build_report():,} main-report words).")
