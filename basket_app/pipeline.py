import csv
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable


REQUIRED_COLUMNS = ("Member_number", "Date", "itemDescription")


@dataclass(frozen=True)
class BasketItem:
    member_number: int
    purchase_date: str
    item_name: str
    quantity: int


@dataclass(frozen=True)
class CleanResult:
    items: list[BasketItem]
    source_rows: int
    rejected_rows: int
    repeated_rows: int


class DataLoader:
    def load(self, path: str | Path) -> list[dict[str, str]]:
        source = Path(path)
        if not source.is_file():
            raise FileNotFoundError(f"Dataset file not found: {source}")
        with source.open("r", encoding="utf-8-sig", newline="") as file:
            return list(self.read(file))

    def read(self, lines: Iterable[str]) -> Iterable[dict[str, str]]:
        reader = csv.DictReader(lines, strict=True)
        if reader.fieldnames is None:
            raise ValueError("The CSV is empty or has no header row.")
        missing = set(REQUIRED_COLUMNS) - set(reader.fieldnames)
        if missing:
            raise ValueError(f"CSV is missing required columns: {', '.join(sorted(missing))}")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("The CSV contains duplicate column names.")
        return reader


class DataCleaner:
    def clean(self, rows: Iterable[dict[str, str]]) -> CleanResult:
        counts: Counter[tuple[int, str, str]] = Counter()
        source_rows = 0
        rejected_rows = 0

        for row in rows:
            source_rows += 1
            member_value = (row.get("Member_number") or "").strip()
            date_value = (row.get("Date") or "").strip()
            item_value = " ".join((row.get("itemDescription") or "").split()).casefold()
            if not member_value or not date_value or not item_value:
                rejected_rows += 1
                continue
            try:
                member_number = int(member_value)
                purchase_date = datetime.strptime(date_value, "%d-%m-%Y").date().isoformat()
            except ValueError:
                rejected_rows += 1
                continue
            if member_number <= 0:
                rejected_rows += 1
                continue
            counts[(member_number, purchase_date, item_value)] += 1

        items = [
            BasketItem(member, purchase_date, item_name, quantity)
            for (member, purchase_date, item_name), quantity in sorted(counts.items())
        ]
        repeated_rows = sum(item.quantity - 1 for item in items)
        return CleanResult(items, source_rows, rejected_rows, repeated_rows)


class DataExporter:
    """Write the cleaned basket lines in a reusable CSV format."""

    def export_cleaned(self, result: CleanResult, path: str | Path) -> Path:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(("member_number", "purchase_date", "item_name", "quantity"))
            writer.writerows(
                (item.member_number, item.purchase_date, item.item_name, item.quantity)
                for item in result.items
            )
        return destination
