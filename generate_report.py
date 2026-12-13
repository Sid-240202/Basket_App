from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev
from xml.etree import ElementTree

from docx import Document as create_document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.enum.table import WD_TABLE_ALIGNMENT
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
OUTPUT_PATH = PROJECT_ROOT / "build" / "Basketly_Final.docx"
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
    document: DocumentType, headers: list[str], rows: list[list[str]], main_text: list[str],
    *, font_size: float = 10,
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
                    run.font.size = Pt(font_size)
    main_text.extend(headers)
    main_text.extend(cell for row in rows for cell in row)


def add_figure(container, filename: str, caption: str, height_mm: int, *, paired=False, new_page=False) -> None:
    paragraph = container.paragraphs[0] if paired else container.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.page_break_before = new_page
    paragraph.paragraph_format.space_after = Pt(2)
    paragraph.paragraph_format.line_spacing = 1
    path = PROJECT_ROOT / "screenshots" / filename
    picture = paragraph.add_run().add_picture(str(path), width=Mm(83 if paired else 155))
    height_limit = Mm(height_mm)
    if picture.height > height_limit:
        picture.width = int(picture.width * (height_limit / picture.height))
        picture.height = height_limit
    picture._inline.docPr.set("descr", caption)
    label = container.add_paragraph(caption, style="Caption")
    label.alignment = WD_ALIGN_PARAGRAPH.CENTER


def add_figure_pages(document: DocumentType, figures: list[tuple[str, str]]) -> None:
    # Rows specify a height limit in millimetres and one or two figure numbers.
    pages = [
        [(72, 1), (92, 2), (53, 3)],
        [(92, 4), (50, 5, 6), (76, 7)],
        [(46, 8), (43, 9), (64, 10, 11), (55, 12)],
        [(94, 13), (71, 14), (70, 15)],
        [(77, 16), (83, 17, 18), (50, 19)],
    ]
    for page, rows in enumerate(pages):
        for row, (height, *numbers) in enumerate(rows):
            if len(numbers) == 1:
                add_figure(document, *figures[numbers[0] - 1], height, new_page=page > 0 and row == 0)
            else:
                table = document.add_table(rows=1, cols=2)
                table.alignment = WD_TABLE_ALIGNMENT.CENTER
                for cell, number in zip(table.rows[0].cells, numbers):
                    add_figure(cell, *figures[number - 1], height, paired=True)


def add_reference(document: DocumentType, text: str, italic_title: str | None = None) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.left_indent = Inches(0.3)
    paragraph.paragraph_format.first_line_indent = Inches(-0.3)
    paragraph.paragraph_format.space_after = Pt(2)
    paragraph.paragraph_format.line_spacing = Pt(11)
    paragraph.paragraph_format.keep_together = True
    if italic_title and italic_title in text:
        before, after = text.split(italic_title, 1)
        paragraph.add_run(before)
        paragraph.add_run(italic_title).italic = True
        paragraph.add_run(after)
    else:
        paragraph.add_run(text)
    for run in paragraph.runs:
        run.font.size = Pt(9.5)


def count_words(text: str) -> int:
    # Word splits en-dash pairs such as member–date while retaining hyphenated terms.
    return len(text.replace("–", " ").replace("—", " ").split())


def update_word_metadata(document: DocumentType) -> None:
    total = sum(count_words(Paragraph(p, document).text) for p in document.element.body.xpath(".//w:p"))
    props = next(part for part in document.part.package.parts if str(part.partname) == "/docProps/app.xml")
    root = ElementTree.fromstring(props.blob)
    root.find("{*}Words").text = str(total)
    props._blob = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def add_page_number(document: DocumentType) -> None:
    paragraph = document.sections[0].footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    paragraph._p.append(field)


def add_code(document: DocumentType, code: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.keep_together = True
    paragraph.paragraph_format.line_spacing = Pt(11)
    run = paragraph.add_run(code)
    run.font.name = "Courier New"
    run.font.size = Pt(9)


def add_repository_link(document: DocumentType) -> None:
    paragraph = document.add_paragraph("GitHub repository ")
    link = OxmlElement("w:hyperlink")
    relation = paragraph.part.relate_to(GITHUB_REPOSITORY_URL, RT.HYPERLINK, is_external=True)
    link.set(qn("r:id"), relation)
    link.set(qn("w:history"), "1")
    link_run = paragraph.add_run(GITHUB_REPOSITORY_URL)
    link_run.font.color.rgb = GREEN
    link_run.underline = True
    link.append(link_run._r)
    paragraph._p.append(link)


def add_contents(document, summary):
    """Use the same headings and page boundaries as the paginated report."""
    title = summary.insert_paragraph_before("Table of contents")
    title.paragraph_format.page_break_before = True
    title.paragraph_format.space_after = Pt(24)
    title.runs[0].font.size = Pt(25)
    title.runs[0].font.bold = True
    title.runs[0].font.color.rgb = GREEN
    page = 3
    for heading in list(document.paragraphs):
        if not heading.style.name.startswith("Heading"):
            continue
        name = heading.text
        if name.startswith(("SQL example", "B.", "C.")):
            continue
        if name.startswith("Appendix B."):
            page += 5
        elif name.startswith("Appendix D."):
            page += 2
        elif name != "Summary" and heading.paragraph_format.page_break_before:
            page += 1
        row = summary.insert_paragraph_before()
        sub = heading.style.name == "Heading 2"
        fmt = row.paragraph_format
        fmt.left_indent = Mm(7 if sub else 0)
        fmt.space_before = Pt(8 if name in ("References", "Appendix A. Figures and test evidence") else 0)
        fmt.space_after = Pt(7)
        fmt.tab_stops.add_tab_stop(Mm(176), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        label = row.add_run(name)
        label.bold = not sub
        label.font.color.rgb = MUTED if sub else GREEN
        row.add_run(f"\t{page}").bold = True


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
    gaps = [100 * (fold.baseline_rate - fold.graph_rate) for fold in folds]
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
    document.core_properties.subject = "WM9QF-15 Individual reflective report"
    section = document.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.top_margin = section.bottom_margin = Mm(15)
    section.left_margin = section.right_margin = Mm(16)
    section.footer_distance = Mm(7)
    add_page_number(document)

    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(11)
    normal.font.color.rgb = INK
    normal.paragraph_format.line_spacing = 1.05
    normal.paragraph_format.space_after = Pt(4)
    for level, size in ((1, 15), (2, 12)):
        style = document.styles[f"Heading {level}"]
        style.font.name = "Arial"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = GREEN
        style.paragraph_format.space_before = Pt(7)
        style.paragraph_format.space_after = Pt(4)
    caption = document.styles["Caption"]
    caption.font.name = "Arial"
    caption.font.size = Pt(9)
    caption.font.italic = False
    caption.font.color.rgb = MUTED
    caption.paragraph_format.space_before = Pt(1)
    caption.paragraph_format.space_after = Pt(5)
    caption.paragraph_format.line_spacing = 1

    main_text: list[str] = []
    title = document.add_paragraph()
    title.paragraph_format.space_before = Mm(55)
    title.paragraph_format.space_after = Pt(8)
    run = title.add_run("Basketly")
    run.bold = True
    run.font.size = Pt(48)
    run.font.color.rgb = GREEN
    main_text.append(run.text)
    subtitle = document.add_paragraph("Supermarket Basket Analytics")
    subtitle.runs[0].font.size = Pt(23)
    subtitle.paragraph_format.space_after = Pt(34)
    border = OxmlElement("w:pBdr")
    rule = OxmlElement("w:bottom")
    for key, val in dict(val="single", sz="16", space="16", color="1D4E44").items():
        rule.set(qn("w:" + key), val)
    border.append(rule)
    subtitle._p.get_or_add_pPr().append(border)
    main_text.append(subtitle.text)
    for text in (
        "WM9QF-15 Programming for Artificial Intelligence",
        "Individual reflective report · 14 December 2026",
    ):
        paragraph = document.add_paragraph(text)
        paragraph.runs[0].font.size = Pt(13)
        paragraph.paragraph_format.space_after = Pt(10)
        main_text.append(text)
    word_count_paragraph = document.add_paragraph("Main report word count: calculating…")
    word_count_paragraph.paragraph_format.space_after = Pt(10)

    summary_heading = document.add_heading("Summary", level=1)
    summary_heading.paragraph_format.page_break_before = True
    main_text.append("Summary")
    add_paragraph(
        document,
        f"Basketly helps supermarket teams see which products sell most often, when shopping activity "
        f"changes and which products shoppers buy together. The supplied records cover "
        f"{summary['records']:,} units across {summary['baskets']:,} observed baskets and "
        f"{summary['items']:,} products purchased by {summary['members']:,} members (Anon., n.d.). "
        "Staff can trace a change in demand from the dashboard to the recorded basket lines.",
        main_text,
    )
    add_paragraph(
        document,
        f"The popularity baseline averaged {baseline_mean:.2%} Hit@5, compared with {graph_mean:.2%} "
        f"for the product graph. Hit@5 checks whether one of five suggestions matched another item in "
        f"the basket. Popularity led in {baseline_lead} folds. Whole milk and other vegetables shared "
        f"{pair_baskets} baskets, the highest count, yet their lift was only "
        f"{pair_share_given_right / pair_left_share:.2f}. I would start a recommendation pilot with "
        "popularity and use the graph to investigate which pairings merit a trial.",
        main_text,
    )

    sections = [
        (
            "1. Project Overview",
            (
                "A category manager faces two different questions. Which products appear together most "
                "often, and does knowing one product in a basket improve recommendations? Basketly "
                "answers the first with a database query and tests the second "
                "against a popularity baseline. Its dashboard lets staff trace a result back to individual "
                "purchases, filter by member and period, and export records for demand analysis. The "
                "observations cover 2014 and 2015."
            ),
        ),
        (
            "2. Requirement Analysis",
            (
                "The brief asks for a repeatable path from a three-column CSV to an explanation of "
                "purchasing behaviour (University of Warwick, n.d.-b, n.d.-c). The import must validate dates and "
                "names, preserve quantities and store linked records. Staff need to query, visualise and "
                "export purchases. Administrators also need to add, correct and delete them. Refreshing "
                "the same file must preserve the totals. Section 7 describes the repeat-import test."
            ),
            (
                "Reliability matters most at refresh time. An empty import must leave the existing data "
                "intact. The user guide explains each measure (Figure A12). The browser displays 50 rows "
                "at a time but requests up to 50,000 matching records at once. This covers all 38,006 "
                "stored lines here. For a larger dataset, I would move pagination to the server and "
                "provide a separate export that streams every match."
            ),
        ),
        (
            "3. Software Design and Implementation",
            (
                "The single responsibility principle is easiest to see in the import path (Kayhani, 2026). "
                "DataLoader checks the CSV header and reads rows. DataCleaner returns a CleanResult with "
                "grouped lines and counts of rejected and repeated rows. DataExporter can write that result "
                "without starting the web server. BasketRepository accepts a SQLAlchemy session and saves "
                "the lines. Its item_graph method groups stored product names by transaction and constructs "
                "ItemCooccurrenceGraph (Figures A1, A14 and A19)."
            ),
            (
                "This separation has a limit. BasketRepository both changes records and constructs rankings, "
                "so a new ranking method would touch persistence code. I would split the write operations "
                "from a read interface that supplies baskets, then inject a ranker with a recommend method. "
                "That would apply dependency inversion to the route and the open/closed principle to the "
                "ranker. An FP-Growth adapter could return product names and support counts through the "
                "same API. A small in-memory basket provider could then test both rankers without PostgreSQL."
            ),
            (
                "FastAPI validates requests, UserRepository handles account lookups and ActivityLogger records "
                "changes. TaskService checks collaboration permissions separately (Figures A16 and A17). "
                "Appendices D and E map the files and access rules."
            ),
        ),
        (
            "4. Dataset Preparation and Database Design",
            (
                f"All {summary['records']:,} rows supplied a product, a positive member number and a valid "
                f"date. The cleaner rejected {clean_result.rejected_rows} rows. It parsed day–month–year "
                "dates and removed extra spaces and case differences in 823 rows. Trailing spaces affected "
                "cream cheese (358) and roll products (82). Case folding changed UHT-milk (323) and Instant "
                f"food products (60). The distinct label count stayed at {summary['items']}."
            ),
            (
                f"Grouping by member and day merges any visits that occurred on the same date. Treating "
                f"{clean_result.repeated_rows:,} repeated member–date–product rows as extra units gives "
                f"{len(clean_result.items):,} stored lines. The file cannot distinguish repeat purchases "
                f"from recording errors. Counting each product only once would change {baskets_with_repeats:,} "
                f"baskets and lower the mean from {mean_basket_size:.2f} units to {mean_distinct_items:.2f} "
                "distinct products. Keeping quantity supports demand analysis while counting presence once "
                "prevents repeated milk entries from inflating pair weights."
            ),
            (
                "In PostgreSQL, member_number and item_id identify members and products. Each transaction "
                "has a primary key, a member foreign key and a unique member–date pair. The two foreign keys "
                "in basket_items form its composite primary key. A check requires positive quantity "
                "(Croft, 2026b). Figures A13 and A18 show the purchase, account and task tables."
            ),
            (
                "Figure A13 shows transactions.purchase_date as TEXT at revision 0003. "
                "Revision 0005 keeps that type. "
                "A new CHECK constraint requires YYYY-MM-DD and uses a temporary DATE cast to reject "
                "impossible dates. ISO text sorts chronologically. Changing the column itself to DATE "
                "would simplify date arithmetic. On a local copy, the upgrade retained 14,963 "
                "transactions and 38,765 units. The member and date indexes served selective lookups in "
                "Appendix C.1. An item index supports joins. The date lookup matched 23 rows and the "
                "member lookup matched ten. A monthly chart reads the whole period, so these plans "
                "give little indication of how quickly the chart will load."
            ),
            (
                "Import replaces the shared records in one transaction. Adding an existing line increases "
                "its quantity. Editing replaces that quantity, and deleting the last line removes the empty "
                "basket. Appendix C.1 shows the write statements. The read query below counts each pair "
                "once by ordering its item IDs."
            ),
        ),
        (
            "5. Data Structures and Algorithms",
            (
                "An undirected graph represents each product as a node. Each edge counts distinct baskets "
                "containing both endpoints. For milk, vegetables and rolls, one basket adds three edges of "
                "weight one. The adjacency list stores both directions, so a lookup starts directly at the "
                "selected product. A one-hop search keeps every suggestion traceable to actual shared baskets. "
                "A second hop through a popular staple could connect two products never purchased together."
            ),
            (
                f"The graph contains {graph_edge_count:,} of {possible_graph_edges:,} possible edges "
                f"({graph_edge_count / possible_graph_edges:.1%} density). At just 167 products, a compact "
                "matrix of 27,889 cells could compete with Python dictionaries. The list uses O(V + E) "
                "space for V products and E observed pairs. It becomes more attractive as a catalogue grows "
                "if each product still has relatively few partners. Whole milk leads on weighted degree "
                f"with {item_graph.most_connected(1)[0][1]:,} partner occurrences. A basket with three "
                "other products contributes three to this measure."
            ),
            (
                "For R input rows and k distinct products per basket, the algorithm deduplicates names, "
                "sorts them and visits k(k−1)/2 pairs. With bounded name lengths and expected constant-time "
                "dictionary access, the pair loop dominates sorting. Construction takes O(R + Σk²) time "
                "(Croft, 2026a). The largest basket here has ten distinct products, giving at most 45 pairs. "
                "With that bound, work grows approximately linearly in R."
            ),
            (
                "Median construction time was 12.29 ms for 38,765 grouped input rows and 117.69 ms for "
                "387,650 rows made by repeating the baskets ten times. This measures volume at a fixed "
                "product mix. Larger baskets could make the quadratic term more important (Appendix C.4). "
                "For d neighbours, heapq.nsmallest selects h suggestions in O(d log(h+1)) time when h < d. "
                "It orders by descending weight, breaking ties alphabetically. Requesting every neighbour "
                "uses a full O(d log d) sort."
            ),
        ),
        (
            "6. Basket Patterns and Their Implications for Recommendations",
            (
                f"The frequency chart counts units. {most_popular_name.capitalize()} led with "
                f"{most_popular_count:,}. The monthly chart counts baskets across all 24 months and the "
                "size chart counts units per basket (Figure A2). Direct labels and dated ticks help staff "
                "interpret the scales (Government Analysis Function, n.d.). Filters for member, item, dates "
                "and minimum basket size let analysts export the underlying lines (Figure A3)."
            ),
            (
                f"Basket counts fell from 7,981 in 2014 to 6,982 in 2015, yet recorded units rose from "
                f"18,277 to 20,488. The mean grew from 2.29 to 2.93 units per basket. Coverage or recording "
                f"changes could explain this pattern. I would check collection practices before inferring "
                f"a change in shopping habits. The busiest day was {busiest_date.day} {busiest_date:%B %Y} "
                f"with {busiest_day_baskets} baskets."
            ),
            (
                "Member 3180 led by volume with 36 units in ten baskets. At the other extreme, 349 members "
                "(9.0%) appeared on only one day. Their purchase histories give little basis for estimating "
                "repeat behaviour. Similarly, 205 baskets contained just one distinct product. They inform "
                "popularity but supply no product pairs."
            ),
            (
                f"The least purchased products, {least_popular_label}, each appeared once. "
                f"Any pairing involving either rests on at most one observation. By comparison, "
                f"{pair_left} and {pair_right} shared {pair_baskets} baskets "
                f"(Figure A4). Other vegetables occurred in {pair_baskets} of {basket_presence[pair_right]:,} "
                f"milk baskets ({pair_share_given_right:.1%}), below their overall rate of "
                f"{basket_presence[pair_left]:,}/{summary['baskets']:,} ({pair_left_share:.1%}). "
                f"Dividing the two rates gives a lift of {pair_share_given_right / pair_left_share:.2f}. "
                "The most frequent pair occurred about 23% less often than independence predicts. That "
                "weakens the case for a joint display based solely on the pair count."
            ),
            (
                "A next step would be to rank association rules by lift after imposing minimum support, "
                "which limits extreme scores from rare items. FP-Growth could find larger product sets "
                "(Apache Software Foundation, n.d.-b). A member–product matrix could support collaborative "
                "filtering (Apache Software Foundation, n.d.-a). For segmentation, recency, basket frequency "
                "and typical size are available. Features must be built from training data alone to avoid "
                "leaking later purchases into predictions."
            ),
        ),
        (
            "7. Testing and Debugging",
            (
                "Figure A6 records five runs of 39 passing tests. Appendix C.4 breaks down the suite by "
                "test class. In a subsequent run, the extended API test "
                "test_admin_import_supports_all_analyst_analytics_and_filters imported the same fixture "
                "twice. Both imports returned five units, two baskets, three products and two members. "
                "In Figure A7, "
                "test_import_normalizes_names_and_preserves_repeated_rows_as_quantity checks that two milk "
                "rows survive as two units. The test_graph_recommends_items_sharing_the_most_baskets case "
                "checks that the same basket adds only one bread–milk edge. The SQL query independently "
                f"returned {milk_pair_count} baskets for milk and {milk_partner}."
            ),
            (
                "The earlier dashboard truncated the chart to twelve months. It could also show a late "
                "response beneath a newer product selection. The chart now plots all returned months and "
                "only the latest request can populate the suggestions. A browser check deliberately delayed "
                "the beef response until whole milk was selected. Milk retained its five partners with "
                "counts 222, 209, 174, 167 and 134. The selected product never appeared among them."
            ),
        ),
    ]

    for heading, *paragraphs in sections:
        section_heading = document.add_heading(heading, level=1)
        if heading.startswith(("4.", "5.", "7.")):
            section_heading.paragraph_format.page_break_before = True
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
                "A repeated unit cannot increase this count because the query counts distinct transactions.",
                main_text,
            )

    closing_sections = [
        (
            "7.1 Handling mistakes and service errors",
            "A reversed date range and a zero quantity both return HTTP 422. A missing source file "
            "returns 400 and a missing basket line returns 404. Tests compared totals before and after "
            "these requests. For a database failure the client receives a reference that staff can match "
            "to the route and SQLSTATE in the server log (Figure A8).",
        ),
        (
            "7.2 Protecting purchase records and access",
            "SQLAlchemy binds filter values separately from SQL. An apostrophe in a test product name "
            "remained part of the value (Figure A9). The API checks administrator access before shared "
            "edits (Figure A5) and invalidates sessions after role or password changes (Figures A10 and "
            "A11). Private uploads are scoped to the signed-in account (Figure A15).",
        ),
        (
            "7.3 Comparing recommendations",
            f"Each member belonged to one test fold. Within each held-out basket with at least two "
            f"distinct products, each product served once as the known item. A hit means at least one "
            f"other product appeared among the first five suggestions. This weights larger baskets more "
            f"heavily because they generate more queries. Both methods excluded the known product.",
            "The baseline ranks products by training baskets containing them, breaking ties alphabetically. "
            "The graph returns only observed neighbours, with no popularity fallback. In ten folds it "
            f"offered fewer than five suggestions for {sum(r.short_lists for r in folds)} queries, "
            f"including {sum(r.unseen_anchors for r in folds)} with unseen products (Appendix B.1). "
            f"Filling every spare slot could recover at most {sum(r.short_lists for r in folds)} of "
            f"the {sum(r.baseline_hits - r.graph_hits for r in folds)} extra hits for popularity.",
            "Consider a basket containing milk, bread and cheese. With milk as the known product, "
            "suggesting either bread or cheese earns one hit. Suggesting both still earns one. A very "
            "common product can therefore earn many hits even when it has little connection to the "
            "known item. This helps explain why a graph that describes purchases accurately can lose "
            "to a ranking that ignores the item altogether.",
            f"Popularity averaged {baseline_mean:.2%} Hit@5 against {graph_mean:.2%} across {FOLDS} folds. "
            f"Its paired advantage ranged from {min(gaps):.2f} to {max(gaps):.2f} percentage points "
            f"(mean {mean(gaps):.2f}). The five-fold check agreed. Appendix B reports the sample standard "
            "deviations. Shared training members across folds limit any claim of statistical independence. "
            "The test measures recovery of basket contents. A live trial would be needed to measure shopper response.",
        ),
        (
            "8. Engineering Choices and Trade-offs",
            "I would keep PostgreSQL for the shared dashboard. An analyst may be reading a basket "
            "while an administrator replaces the dataset. A transaction keeps the replacement together, "
            "so a query sees a complete version. SQLite would simplify a single-user prototype. "
            "SQLAlchemy maps rows to Python objects, while Alembic records the sequence of schema "
            "changes. That extra deployment step made it possible to add the date constraint separately.",
            "For this ranking I prefer the small adjacency list. The code shows exactly when a pair "
            "gains weight and how a tie is resolved. NetworkX would be useful for comparing centrality "
            "measures. The standard unittest runner already discovers the suite, although pytest fixtures "
            "could reduce repeated setup for database roles.",
            "FastAPI returns filtered records. The browser exports every fetched row, including records "
            "on other pages. Streamlit would make an initial dashboard "
            "quicker to build. The browser interface gives finer control over the display, with a cost "
            "illustrated by the delayed response in Section 7.",
        ),
        (
            "8.1 Checking results against the data",
            "I requested evidence for the repeat import and the short recommendation lists. OpenAI Codex "
            "extended the import test and ran the suite. Both imports returned the same totals. A separate "
            "test confirmed that two milk rows within one import still counted as two units.",
            "Codex added per-fold counts to the exports in Appendix B. Only 18 of 37,801 queries returned "
            "fewer than five suggestions. Filling every empty slot could therefore close at most 18 of "
            "the 647 hits separating the rankings.",
            "Codex also wrote and ran a second implementation that counted ordered pairs from the CSV "
            "and sorted all candidates. It matched the hit totals in every fold. Both implementations "
            "group visits by member and day, so neither can distinguish two visits on the same day.",
        ),
        (
            "8.2 AI disclosure",
            "I used ChatGPT for planning and drafting, GitHub Copilot for design and coding, and "
            "OpenAI Codex for implementation, testing and report revisions. Claude audited the draft "
            "against the CSV, screenshots and citations and estimated Hit@5 separately.",
            "I requested corrections after the audit. Codex checked the SQL count of 222 against the "
            "graph, restored all 24 months to the chart and fixed the display of outdated suggestions. "
            "I made no direct edits to the report, code or dataset.",
            "The report credits the supplied dataset and cites the group project’s design influence "
            "(Appendix C.7). I did not copy or adapt its code, schema or CSS. The repository preserves "
            "the revision history and tests for review.",
        ),
        (
            "9. Critical Reflection and Future Improvements",
            "The graph explains shared demand well, yet popularity won every fold. I would pilot the "
            "simpler ranking first, then evaluate lift with a support threshold on later dates and report "
            "results separately for common and rare items. Receipt IDs would separate same-day visits. "
            "The absence of prices and inventory records rules out estimates of revenue or stockouts.",
            "At 12.29 ms per build, I would first measure database transfer and cache rankings until the "
            "next committed edit. A cloud PostgreSQL instance still needs selective indexes and monitoring "
            "of query plans. At larger volumes, Dask or Spark could partition complete baskets, count pairs "
            "in parallel and merge the counts. GPU acceleration would need a benchmark showing that "
            "batch computation repays the cost of encoding names and transferring data.",
        ),
        (
            "10. Conclusion",
            "Basketly links CSV validation, relational storage and a weighted graph in a workflow staff can "
            "audit from chart to transaction. The milk example shows why the denominator matters. A pair "
            "can lead on count yet occur less often than expected. Comparing rankings on held-out members "
            "provides a practical starting point for a future recommendation trial.",
        ),
    ]
    for heading, *paragraphs in closing_sections:
        level = 2 if heading.startswith(("7.", "8.1", "8.2")) else 1
        section_heading = document.add_heading(heading, level=level)
        if heading.startswith("8. "):
            section_heading.paragraph_format.page_break_before = True
        main_text.append(heading)
        for paragraph in paragraphs:
            add_paragraph(document, paragraph, main_text)


    document.add_heading("References", level=1).paragraph_format.page_break_before = True
    references = [
        (
            "Alembic (n.d.) Tutorial. Alembic documentation. Available at: "
            "https://alembic.sqlalchemy.org/en/latest/tutorial.html (Accessed: 9 December 2026).",
            "Tutorial",
        ),
        (
            "Anon. (n.d.) Supermarket_dataset_PAI.csv [Dataset]. Supplied for WM9QF-15 "
            "Programming for Artificial Intelligence.",
            "Supermarket_dataset_PAI.csv",
        ),
        (
            "Apache Software Foundation (n.d.-a) Collaborative Filtering. Apache Spark documentation. "
            "Available at: https://spark.apache.org/docs/latest/ml-collaborative-filtering.html "
            "(Accessed: 9 December 2026).",
            "Collaborative Filtering",
        ),
        (
            "Apache Software Foundation (n.d.-b) Frequent Pattern Mining. Apache Spark documentation. "
            "Available at: https://spark.apache.org/docs/latest/ml-frequent-pattern-mining.html "
            "(Accessed: 9 December 2026).",
            "Frequent Pattern Mining",
        ),
        (
            "Croft, D. (2026a) Fundamentals of Algorithms [Lecture slides]. WM9QF-15 "
            "Programming for Artificial Intelligence. University of Warwick.",
            "Fundamentals of Algorithms",
        ),
        (
            "Croft, D. (2026b) Structured Query Language [Lecture slides]. WM9QF-15 Programming for Artificial "
            "Intelligence. University of Warwick.",
            "Structured Query Language",
        ),
        (
            "Croft, D. (2026c) Testing Python [Lecture slides]. WM9QF-15 Programming for "
            "Artificial Intelligence. University of Warwick.",
            "Testing Python",
        ),
        (
            "FastAPI (n.d.-a) Handling Errors. Available at: "
            "https://fastapi.tiangolo.com/tutorial/handling-errors/ (Accessed: 9 December 2026).",
            "Handling Errors",
        ),
        (
            "FastAPI (n.d.-b) OAuth2 with Password (and hashing), Bearer with JWT tokens. "
            "Available at: https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/ "
            "(Accessed: 9 December 2026).",
            "OAuth2 with Password (and hashing), Bearer with JWT tokens",
        ),
        (
            "Government Analysis Function (n.d.) Accessible charts: a checklist of the basics. "
            "Available at: https://analysisfunction.civilservice.gov.uk/policy-store/charts-a-checklist/ "
            "(Accessed: 9 December 2026).",
            "Accessible charts: a checklist of the basics",
        ),
        (
            "Group Project Team (2026) Campus Learning Resource Booking System [Group presentation]. "
            "WM9QF-15 Programming for Artificial Intelligence. University of Warwick.",
            "Campus Learning Resource Booking System",
        ),
        (
            "Kayhani, A. (2026) Classes and Object-oriented Programming [Lecture slides]. "
            "WM9QF-15 Programming for Artificial Intelligence, Week 2. University of Warwick.",
            "Classes and Object-oriented Programming",
        ),
        (
            "OWASP (n.d.-a) Authorization Cheat Sheet. Available at: "
            "https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "Authorization Cheat Sheet",
        ),
        (
            "OWASP (n.d.-b) File Upload Cheat Sheet. Available at: "
            "https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "File Upload Cheat Sheet",
        ),
        (
            "OWASP (n.d.-c) Logging Cheat Sheet. Available at: "
            "https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "Logging Cheat Sheet",
        ),
        (
            "OWASP (n.d.-d) Session Management Cheat Sheet. Available at: "
            "https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html "
            "(Accessed: 9 December 2026).", "Session Management Cheat Sheet",
        ),
        (
            "Pydantic (n.d.) Fields. Available at: "
            "https://docs.pydantic.dev/latest/concepts/fields/ (Accessed: 9 December 2026).",
            "Fields",
        ),
        (
            "Python Software Foundation (n.d.) unittest — Unit testing framework. Available at: "
            "https://docs.python.org/3/library/unittest.html (Accessed: 9 December 2026).",
            "unittest — Unit testing framework",
        ),
        (
            "python-dotenv (n.d.) Getting Started. Available at: "
            "https://bbc2.github.io/python-dotenv/ (Accessed: 9 December 2026).",
            "Getting Started",
        ),
        (
            "scikit-learn developers (n.d.) Cross-validation iterators for grouped data. "
            "Available at: https://scikit-learn.org/stable/modules/cross_validation.html"
            "#cross-validation-iterators-for-grouped-data (Accessed: 9 December 2026).",
            "Cross-validation iterators for grouped data",
        ),
        (
            "SQLAlchemy (n.d.-a) bindparam. SQLAlchemy 2.0 Documentation. Available at: "
            "https://docs.sqlalchemy.org/en/20/core/sqlelement.html#sqlalchemy.sql.expression.bindparam "
            "(Accessed: 9 December 2026).",
            "bindparam",
        ),
        (
            "SQLAlchemy (n.d.-b) ORM Quick Start. SQLAlchemy 2.0 Documentation. Available at: "
            "https://docs.sqlalchemy.org/en/20/orm/quickstart.html (Accessed: 9 December 2026).",
            "ORM Quick Start",
        ),
        (
            "Supabase (n.d.-a) Auth. Supabase Documentation. Available at: "
            "https://supabase.com/docs/guides/auth (Accessed: 9 December 2026).",
            "Auth",
        ),
        (
            "Supabase (n.d.-b) Database. Supabase Documentation. Available at: "
            "https://supabase.com/docs/guides/database/overview (Accessed: 9 December 2026).",
            "Database",
        ),
        (
            "Supabase (n.d.-c) Data REST API. Supabase Documentation. Available at: "
            "https://supabase.com/docs/guides/api (Accessed: 9 December 2026).",
            "Data REST API",
        ),
        (
            "Supabase (n.d.-d) Row Level Security. Supabase Documentation. Available at: "
            "https://supabase.com/docs/guides/database/postgres/row-level-security "
            "(Accessed: 9 December 2026).", "Row Level Security",
        ),
        (
            "University of Warwick (n.d.-a) Activity 1: File Handling, Exception Handling and "
            "Advanced Structures [Class activity]. WM9QF-15 Programming for Artificial "
            "Intelligence, Week 2. Course material.",
            "Activity 1: File Handling, Exception Handling and Advanced Structures",
        ),
        (
            "University of Warwick (n.d.-b) PAI WM9QF-15 Individual Assessment Scenario "
            "[Assessment scenario]. WM9QF-15 Programming for Artificial Intelligence. "
            "Course material.",
            "PAI WM9QF-15 Individual Assessment Scenario",
        ),
        (
            "University of Warwick (n.d.-c) PAI WM9QF-15 Individual – Coursework Brief and Front Sheet "
            "PGT [Coursework brief]. WM9QF-15 Programming for Artificial Intelligence. Course material.",
            "PAI WM9QF-15 Individual – Coursework Brief and Front Sheet PGT",
        ),
        (
            "University of Warwick (n.d.-d) PAI WM9QF-15 PGT 100-Point Student-facing Marking "
            "Rubric [Assessment rubric]. WM9QF-15 Programming for Artificial Intelligence. "
            "Course material.",
            "PAI WM9QF-15 PGT 100-Point Student-facing Marking Rubric",
        ),
    ]
    for reference, italic_title in references:
        add_reference(document, reference, italic_title)

    document.add_heading("Appendix A. Figures and test evidence", level=1).paragraph_format.page_break_before = True
    document.add_paragraph(
        "Figures A2–A4 use the full course dataset. Record edits, validation, accounts, private "
        "uploads and team tasks use test records. Figures A6–A9 show recorded terminal output."
    )
    figures = [
        ("architecture_schema.png", "Figure A1. How the dashboard, purchase checks and database work together."),
        ("dashboard.png", "Figure A2. Recorded units, 24 monthly basket counts (January 2014 to December 2015) and basket sizes."),
        ("filters.png", "Figure A3. Finding and exporting the purchase records behind a result."),
        ("relationships.png", "Figure A4. Full dataset. SQL ranks all pairs on the left. The graph ranks partners of whole milk on the right."),
        ("management.png", "Figure A5. A test record for member 99,999 demonstrates administrator edits."),
        ("unit_tests.png", "Figure A6. Timestamped results from five discovery runs. All 39 tests passed in each run."),
        ("integration_tests.png", "Figure A7. Seven PostgreSQL repository tests extracted from the first run, followed by the suite total."),
        ("http_validation.png", "Figure A8. Targeted rerun of the HTTP validation and database error tests."),
        ("sql_parameter_binding.png", "Figure A9. The binding test uses a test record named baker’s bread. The second test checks the query allowlist."),
        ("admin_accounts.png", "Figure A10. Managing account access and checking the history of changes."),
        ("account_settings.png", "Figure A11. Viewing an account profile and changing its password."),
        ("user_guide.png", "Figure A12. In-app guidance on interpreting basket results."),
        ("database_schema.png", "Figure A13. Core schema at revision 0003. Revision 0005 adds a date check to transactions."),
        ("program_flow.png", "Figure A14. From signing in to viewing or changing records."),
        ("private_dataset.png", "Figure A15. Private test file with five units, two members and dates in 2020."),
        ("team_tasks.png", "Figure A16. Assigning work and sharing a task list with viewers and editors."),
        ("task_thread.png", "Figure A17. Scripted test record with mentions, rapid replies and a literal <example> string."),
        ("collaboration_schema.png", "Figure A18. How the database links task lists, members, assignments and comments."),
        ("classes.png", "Figure A19. Class responsibilities from CSV input to export, persistence and graph construction."),
    ]
    add_figure_pages(document, figures)

    document.add_heading("Appendix B. Recommendation evaluation", level=1).paragraph_format.page_break_before = True
    document.add_heading("B.1 Ten-fold evaluation", level=2)
    document.add_paragraph(
        f"Members and baskets are test counts. Scored baskets contain at least two products. "
        f"Gap is popularity minus graph Hit@5 in percentage points. IDs were shuffled with seed {SEED}. Each member "
        "appears in one test fold only (scikit-learn developers, n.d.). Both methods were rebuilt on "
        "the other nine folds for each round. Each item in a held-out basket was used in turn as the "
        "known item. Hit@5 is the share of "
        "queries with at least one correct suggestion in the first five positions."
    )
    add_table(
        document,
        ["Fold", "Members", "Baskets", "Scored", "Queries", "Graph", "Popular", "Gap (pp)"],
        [
            [str(fold.fold), f"{fold.test_members:,}", f"{fold.test_baskets:,}",
             f"{fold.eligible_baskets:,}", f"{fold.queries:,}", f"{fold.graph_rate:.2%}",
             f"{fold.baseline_rate:.2%}", f"{gap:.2f}"]
            for fold, gap in zip(folds, gaps)
        ],
        [],
    )
    document.add_paragraph(
        f"Fold means and sample standard deviations (SD in percentage points). Graph {graph_mean:.2%}, "
        f"SD {stdev(graph_rates) * 100:.2f}. Popularity {baseline_mean:.2%}, "
        f"SD {stdev(baseline_rates) * 100:.2f}. Popularity led in {baseline_lead} folds. "
        f"The evaluation scored {sum(fold.eligible_baskets for fold in folds):,} baskets and "
        f"{sum(fold.queries for fold in folds):,} queries. The paired gap uses unrounded rates."
    )
    document.add_paragraph(
        "Run python validate_recommendations.py for the ten-fold totals below. In "
        "data/recommendation_cross_validation.csv, sum short_lists and unseen_anchors separately. "
        "The second count is a subset of the first."
    )
    add_code(document, (
        f"Queries with fewer than 5 graph suggestions: {sum(r.short_lists for r in folds)}\n"
        f"Of these, anchors unseen in training: {sum(r.unseen_anchors for r in folds)}"
    ))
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

    document.add_paragraph(
        f"Five-fold mean Hit@5 was {mean(r.graph_rate for r in five_folds):.2%} for the graph and "
        f"{mean(r.baseline_rate for r in five_folds):.2%} for popularity. A separate implementation "
        "read the raw CSV, counted ordered pairs directly and fully sorted the candidates. It matched "
        "the hit totals and query counts in all 15 rows of the two evaluation CSVs."
    )

    document.add_heading("Appendix C. SQL and implementation evidence", level=1).paragraph_format.page_break_before = True
    document.add_heading("C.1 Checking pairs, lookups and writes", level=2)
    document.add_paragraph(
        "PostgreSQL 17.11 returned other vegetables, whole milk and 222 for the Section 4 query "
        "after importing the supplied CSV. Figure A4 shows both the SQL ranking and the graph query. "
        "After ANALYZE transactions, the following EXPLAIN ANALYZE extracts show the planner’s choices "
        "on 14,963 rows. Timings describe one local execution. Wider ranges may favour a sequential scan."
    )
    add_code(document, """EXPLAIN ANALYZE SELECT * FROM transactions
WHERE purchase_date = '2015-08-01';
Bitmap Heap Scan on transactions (actual time=0.010..0.015 rows=23 loops=1)
  -> Bitmap Index Scan on ix_transactions_date
     (actual time=0.008..0.008 rows=23 loops=1)
Execution Time: 0.019 ms

EXPLAIN ANALYZE SELECT * FROM transactions WHERE member_number = 3180;
Index Scan using ix_transactions_member on transactions
  (actual time=0.003..0.004 rows=10 loops=1)
Execution Time: 0.006 ms""")
    document.add_paragraph(
        "The following SQLAlchemy statements used bound IDs for an existing basket and an item absent "
        "from it. RETURNING showed quantities 1, 2 and 2 respectively. Rolling back the trial restored "
        "the original 38,006 lines. In the application, the repository also handles repeated items and "
        "empty baskets."
    )
    add_code(document, """INSERT INTO basket_items (transaction_id, item_id, quantity)
VALUES (:t, :i, 1) RETURNING quantity;
UPDATE basket_items SET quantity = 2
WHERE transaction_id = :t AND item_id = :i RETURNING quantity;
DELETE FROM basket_items
WHERE transaction_id = :t AND item_id = :i RETURNING quantity;""")
    document.add_heading("C.2 Rubric mapping", level=2)
    document.add_paragraph("Evidence for the assessed outcomes (University of Warwick, n.d.-d).")
    rubric_rows = [
        ["LO1", "Class design, graph density and heap ranking", "Sections 3 and 5, Figures A1 and A19"],
        ["LO2", "Cleaning, dashboard, testing and evaluation", "Sections 4 and 6–8, Figures A2–A8, Appendix B"],
        ["LO3", "Keys, CRUD, migrations and query plans", "Sections 4 and 7.2, Figures A9 and A13, C.1"],
    ]
    add_table(document, ["Area", "Evidence", "Location"], rubric_rows, [])
    document.add_heading("C.3 Reproducing the results", level=2)
    document.add_paragraph(
        "Follow README.md for setup. SUPABASE_TEST_DB_URL must point to a disposable PostgreSQL "
        "database because the tests recreate its tables. Run these commands in the project directory."
    )
    add_code(document, """python -m unittest discover -s tests -v
python export_cleaned_data.py
python validate_recommendations.py
python validate_recommendations.py --folds 5
python benchmark_graph.py""")
    document.add_heading("C.4 Performance and functional verification", level=2).paragraph_format.page_break_before = True
    document.add_paragraph(
        "The benchmark timed the graph constructor after grouping raw rows by member and date. "
        "It excluded file access, grouping and database I/O. Each size had one warm-up and seven timed "
        "builds on Python 3.15.2, macOS arm64. Repeating the basket list preserves basket sizes and "
        "product frequencies in proportion."
    )
    add_table(document, ["Input rows", "Baskets", "Range (ms)", "Median (ms)"], [
        ["38,765", "14,963", "12.08–12.73", "12.29"],
        ["387,650", "149,630", "116.63–118.02", "117.69"],
    ], [])
    document.add_paragraph(
        "The table records the original run. Repeating the same seven-trial benchmark on "
        "13 December gave medians of 11.60 ms and 110.94 ms. Both runs took about 9.6 times "
        "as long for ten times the input. Absolute times depend on the machine and its workload."
    )
    document.add_paragraph(
        "On 12 December 2026, five unittest runs took 2.57–2.78 seconds each "
        "(Croft, 2026c; Python Software Foundation, n.d.). The verbose discovery log groups 27 "
        "PostgreSQL tests into AuthenticationApiTests (14), BasketRepositoryTests (7) and "
        "SupabaseMigrationTests (6). The 12 database-free tests cover configuration (5), security "
        "(4), the pipeline (2) and frontend assets (1). All 39 passed again on 13 December with the "
        "repeat-import assertion. The suite logged deprecation "
        "warnings for the test client and HTTP 422 constant. Targeted reruns in Figures A8 and A9 "
        "suppress warnings. The date test accepts 29 February 2016 and rejects 29 February 2015."
    )
    document.add_paragraph(
        "The browser check counted 24 points and forced responses to arrive out of order. "
        "The latest selection remained visible."
    )
    document.add_heading("C.5 Implementation and data integrity", level=2)
    document.add_paragraph(
        "The file pipeline separates reading, validation and export (University of Warwick, n.d.-a). "
        "BasketRepository uses SQLAlchemy models (SQLAlchemy, n.d.-b). Alembic revisions create or "
        "adopt the core tables (0001), add roles and row-level security (0002), private datasets "
        "(0003), team tasks (0004) and the date constraint (0005) (Alembic, n.d.). The server checks "
        "ownership of private JSONB records because the database owner can bypass row policies "
        "(Supabase, n.d.-d)."
    )
    document.add_heading("C.6 Error handling and permissions", level=2)
    document.add_paragraph(
        "FastAPI and Pydantic validate types, dates and positive quantities (FastAPI, n.d.-a; Pydantic, "
        "n.d.). SQLAlchemy binds values separately from statements (SQLAlchemy, n.d.-a). The example "
        "query route accepts named SELECT queries only. An unknown name returns 404."
    )
    document.add_paragraph(
        "The server checks current roles alongside signed tokens (FastAPI, n.d.-b; OWASP, n.d.-a). "
        "Uploads are limited to 2 MiB and validated before replacement (OWASP, n.d.-b). Moderation and "
        "shared deletions are audited (OWASP, n.d.-c). A stored session version invalidates old tokens "
        "after account changes (OWASP, n.d.-d)."
    )
    document.add_heading("C.7 Technology choices and design influences", level=2)
    document.add_paragraph(
        "Supabase offers managed authentication, PostgreSQL and a REST interface (Supabase, n.d.-a, "
        "n.d.-b, n.d.-c). Basketly keeps CSV validation, authentication and graph ranking in FastAPI. "
        "python-dotenv loads local configuration (python-dotenv, n.d.). The screenshots use test accounts "
        "including evidence_user, demo_analyst, review_owner and review_viewer."
    )
    document.add_paragraph(
        "Role-specific views draw on the Campus Learning Resource Booking System (Group Project Team, "
        "2026, slides 8, 25 and 33). I did not copy or adapt any group code, database schema or CSS. "
        "The comparison covered Python functions, the group’s db/schema.sql and Basketly’s models, "
        "and the styles in ui.py, the mock-ups and app.css. The shared idea was to tailor each "
        "view to the permissions of the user."
    )


    document.add_heading("Appendix D. Project file management", level=1).paragraph_format.page_break_before = True
    add_repository_link(document)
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
            ["Cleaning and ranking", "basket_app/pipeline.py, basket_app/analytics.py, export_cleaned_data.py, benchmark_graph.py",
             "Validate and group basket lines, export the cleaned CSV and rank co-purchased items."],
            ["Inputs and evaluation", "data/ contains the input, cleaned export and fold results. See validate_recommendations.py",
             "Keep the supplied CSV as the input. The export and evaluation scripts regenerate the derived files."],
            ["Verification", "tests/, screenshots/, docs/architecture.svg",
             "Test cases, captured results and the diagrams embedded in the report."],
            ["Report source", "generate_report.py",
             "Generate the local Word report from the tracked figures and results."],
        ],
        [], font_size=9.5,
    )
    document.add_paragraph(
        "Git tracks source files, migration revisions, coursework data and report evidence. "
        "The local .env holds credentials, .venv contains installed dependencies, and data/activity.log "
        "records runtime events. Git excludes these local files and the submission folder."
    )

    document.add_heading("Appendix E. CRUD permissions", level=1).paragraph_format.page_break_before = True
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
        [], font_size=9.5,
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

    word_count = sum(count_words(text) for text in main_text)
    if not 2520 <= word_count <= MAX_MAIN_WORDS:
        raise ValueError(
            f"Main report has {word_count:,} words. Target range is 2,520 to {MAX_MAIN_WORDS:,}."
        )
    word_count_paragraph.text = f"Main report word count: {word_count:,} / {MAX_MAIN_WORDS:,}"
    word_count_paragraph.paragraph_format.space_before = Pt(32)
    word_count_paragraph.runs[0].font.color.rgb = GREEN
    word_count_paragraph.runs[0].bold = True
    add_contents(document, summary_heading)
    OUTPUT_PATH.parent.mkdir(exist_ok=True)
    update_word_metadata(document)
    document.save(str(OUTPUT_PATH))
    return word_count


if __name__ == "__main__":
    print(f"Created {OUTPUT_PATH} ({build_report():,} main-report words).")
