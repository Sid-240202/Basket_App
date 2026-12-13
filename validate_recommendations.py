import argparse
import csv
import random
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from basket_app.analytics import ItemCooccurrenceGraph
from basket_app.pipeline import DataCleaner, DataLoader


ROOT = Path(__file__).resolve().parent
FOLDS = 10
SEED = 42
LIMIT = 5
DATASET = ROOT / "data" / "Supermarket_dataset_PAI.csv"
RESULTS = ROOT / "data" / "recommendation_cross_validation.csv"
FIVE_FOLD_RESULTS = ROOT / "data" / "recommendation_cross_validation_5_fold.csv"


@dataclass(frozen=True)
class FoldResult:
    fold: int
    train_members: int
    test_members: int
    train_baskets: int
    test_baskets: int
    eligible_baskets: int
    queries: int
    graph_hits: int
    baseline_hits: int
    short_lists: int
    unseen_anchors: int

    @property
    def graph_rate(self) -> float:
        return self.graph_hits / self.queries

    @property
    def baseline_rate(self) -> float:
        return self.baseline_hits / self.queries


def evaluate(folds: int = FOLDS) -> list[FoldResult]:
    cleaned = DataCleaner().clean(DataLoader().load(DATASET))
    transactions: dict[int, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for row in cleaned.items:
        transactions[row.member_number][row.purchase_date].append(row.item_name)

    members = sorted(transactions)
    if not 2 <= folds <= len(members):
        raise ValueError(f"Choose between 2 and {len(members)} folds.")
    random.Random(SEED).shuffle(members)
    results = []
    for index in range(folds):
        test_members = set(members[index::folds])
        train = []
        test = []
        for member, baskets in transactions.items():
            partition = test if member in test_members else train
            partition.extend(baskets.values())

        graph = ItemCooccurrenceGraph(train)
        frequency = Counter(item for basket in train for item in basket)
        popular = sorted(frequency, key=lambda item: (-frequency[item], item))[: LIMIT + 1]
        graph_suggestions = {
            item: {name for name, _ in graph.recommend(item, LIMIT)} for item in frequency
        }
        baseline_suggestions = {
            item: set([name for name in popular if name != item][:LIMIT])
            for item in frequency
        }
        unseen_item_baseline = set(popular[:LIMIT])

        graph_hits = baseline_hits = eligible_baskets = queries = 0
        short_lists = unseen_anchors = 0
        for basket in test:
            items = set(basket)
            if len(items) < 2:
                continue
            eligible_baskets += 1
            queries += len(items)
            for anchor in items:
                targets = items - {anchor}
                suggestions = graph_suggestions.get(anchor, ())
                short_lists += len(suggestions) < LIMIT
                unseen_anchors += anchor not in frequency
                graph_hits += bool(targets.intersection(suggestions))
                baseline_hits += bool(
                    targets.intersection(baseline_suggestions.get(anchor, unseen_item_baseline))
                )
        if not queries:
            raise ValueError(f"Fold {index + 1} has no baskets with at least two distinct items.")
        results.append(
            FoldResult(
                fold=index + 1,
                train_members=len(members) - len(test_members),
                test_members=len(test_members),
                train_baskets=len(train),
                test_baskets=len(test),
                eligible_baskets=eligible_baskets,
                queries=queries,
                graph_hits=graph_hits,
                baseline_hits=baseline_hits,
                short_lists=short_lists,
                unseen_anchors=unseen_anchors,
            )
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate item recommendations on held-out members.")
    parser.add_argument("--folds", type=int, choices=(5, FOLDS), default=FOLDS)
    folds = parser.parse_args().folds
    results = evaluate(folds)
    destination = FIVE_FOLD_RESULTS if folds == 5 else RESULTS
    with destination.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(asdict(results[0])), lineterminator="\n")
        writer.writeheader()
        writer.writerows(asdict(result) for result in results)

    print("Fold  Test baskets  Queries  Graph Hit@5  Popularity Hit@5")
    for row in results:
        print(f"{row.fold:>4}  {row.test_baskets:>12,}  {row.queries:>7,}  "
              f"{row.graph_rate:>11.2%}  {row.baseline_rate:>16.2%}")
    print(f"Queries with fewer than {LIMIT} graph suggestions: {sum(r.short_lists for r in results)}")
    print(f"Of these, anchors unseen in training: {sum(r.unseen_anchors for r in results)}")
    print(f"Wrote {destination.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
