from __future__ import annotations

import copy
import json
import threading
from collections import OrderedDict
from collections.abc import Callable

from .domain import GraphFilters


class WorkspaceDataCache:
    """Small process-local cache keyed by the current evidence-data version."""

    def __init__(self, max_graphs: int = 16):
        self._lock = threading.RLock()
        self._version = 1
        self._graphs: OrderedDict[tuple[int, str], dict] = OrderedDict()
        self._max_graphs = max_graphs
        self.graph_build_count = 0

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def invalidate(self) -> int:
        with self._lock:
            self._version += 1
            self._graphs.clear()
            return self._version

    def reset(self) -> None:
        """Clear cached values without changing persisted application data."""
        with self._lock:
            self._version += 1
            self._graphs.clear()
            self.graph_build_count = 0

    def graph(self, filters: GraphFilters, builder: Callable[[], dict]) -> tuple[dict, bool, int]:
        serialized = json.dumps(filters.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        with self._lock:
            version = self._version
            key = (version, serialized)
            cached = self._graphs.get(key)
            if cached is not None:
                self._graphs.move_to_end(key)
                return copy.deepcopy(cached), True, version

            value = builder()
            self.graph_build_count += 1
            self._graphs[key] = copy.deepcopy(value)
            while len(self._graphs) > self._max_graphs:
                self._graphs.popitem(last=False)
            return value, False, version


workspace_cache = WorkspaceDataCache()
