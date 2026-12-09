from pathlib import Path

from basket_app.pipeline import DataCleaner, DataExporter, DataLoader


PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_CSV = DATA_DIR / "Supermarket_dataset_PAI.csv"


def main() -> None:
    rows = DataLoader().load(DEFAULT_CSV)
    result = DataCleaner().clean(rows)
    destination = DataExporter().export_cleaned(
        result, DATA_DIR / "cleaned_basket_items.csv"
    )
    print(
        f"Exported {len(result.items):,} cleaned basket lines to {destination}; "
        f"rejected {result.rejected_rows:,} source rows and consolidated "
        f"{result.repeated_rows:,} repeated rows into quantities."
    )


if __name__ == "__main__":
    main()
