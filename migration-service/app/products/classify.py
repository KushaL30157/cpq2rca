"""Selection, static bundle closure and ordering."""
from collections import defaultdict, deque
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from .config import ProductConfig
from .discover import CHILD, Inventory


@dataclass
class Selection:
    roots: set[str]
    kinds: dict[str, str]
    included: set[str]
    skipped: set[str]
    children: dict[str, set[str]]
    parents: dict[str, set[str]]

    @property
    def dependent(self):
        return self.included - self.roots

    def order(self):
        """Topological, parents first. Keep independent products in stable ID order."""
        cycles = []
        remaining = set(self.included)
        while True:
            graph = {pid: sorted(set(self.parents.get(pid, ())) & remaining) for pid in sorted(remaining)}
            try:
                return list(TopologicalSorter(graph).static_order()), cycles
            except CycleError as exc:
                cycle = tuple(exc.args[1])
                cycles.append(cycle)
                # Keep unrelated branches and shared children available in the
                # preview. Validation propagates the cycle to its ancestors.
                remaining.difference_update(cycle)


def classify(data: Inventory, config: ProductConfig) -> Selection:
    kinds = {pid: "bundle" if data.features.get(pid) or data.options.get(pid) else "standalone"
             for pid in data.products}
    roots = {pid for pid in data.selected if kinds.get(pid) in config.structures or pid not in kinds}
    included, children, parents = set(roots), defaultdict(set), defaultdict(set)
    queue = deque(sorted(roots))
    while queue:
        pid = queue.popleft()
        for option in data.options.get(pid, []):
            child = option.get(CHILD)
            if not child:
                continue
            children[pid].add(child)
            parents[child].add(pid)
            if child not in included:
                included.add(child)
                queue.append(child)
    return Selection(roots, kinds, included, data.selected - included, dict(children), dict(parents))
