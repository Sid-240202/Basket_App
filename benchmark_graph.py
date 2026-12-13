"""Measure construction on pre-grouped source rows at two fixed basket volumes."""

from collections import defaultdict
from platform import machine, python_version
from statistics import median
from timeit import repeat

from basket_app.analytics import ItemCooccurrenceGraph
from basket_app.pipeline import DataLoader
from validate_recommendations import DATASET


def main() -> None:
    grouped = defaultdict(list)
    for row in DataLoader().load(DATASET):
        key = row["Member_number"], row["Date"]
        grouped[key].append(row["itemDescription"])

    print(f"Python {python_version()} on {machine()}. Graph construction only, in milliseconds.")
    for factor in (1, 10):
        baskets = list(grouped.values()) * factor
        # The constructor only reads each basket. Repetition preserves the product mix.
        ItemCooccurrenceGraph(baskets)
        times = repeat(lambda: ItemCooccurrenceGraph(baskets), number=1, repeat=7)
        print(f"{len(baskets):,} baskets, {sum(map(len, baskets)):,} rows")
        print("Trials:", ", ".join(f"{seconds * 1000:.2f}" for seconds in times))
        print(f"Median: {median(times) * 1000:.2f} ms")


if __name__ == "__main__":
    main()
