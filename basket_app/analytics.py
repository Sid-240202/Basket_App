from collections import defaultdict
from heapq import nsmallest
from itertools import combinations


class ItemCooccurrenceGraph:
    def __init__(self, baskets: list[list[str]]) -> None:
        self.adjacency: dict[str, dict[str, int]] = defaultdict(dict)
        for basket in baskets:
            items = sorted({item.strip().casefold() for item in basket if item.strip()})
            for item in items:
                self.adjacency.setdefault(item, {})
            for left, right in combinations(items, 2):
                self.adjacency[left][right] = self.adjacency[left].get(right, 0) + 1
                self.adjacency[right][left] = self.adjacency[right].get(left, 0) + 1

    def recommend(self, item_name: str, limit: int = 5) -> list[tuple[str, int]]:
        neighbours = self.adjacency.get(item_name.strip().casefold(), {})
        return nsmallest(limit, neighbours.items(), key=lambda pair: (-pair[1], pair[0]))

    def most_connected(self, limit: int = 10) -> list[tuple[str, int]]:
        ranks = [(name, sum(edges.values())) for name, edges in self.adjacency.items()]
        return nsmallest(limit, ranks, key=lambda pair: (-pair[1], pair[0]))
