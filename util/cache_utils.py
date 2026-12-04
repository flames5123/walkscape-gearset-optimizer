#!/usr/bin/env python3
"""Thread-safe bounded LRU cache helper.

Pure-Python and stdlib-only so it works identically in the multi-threaded web
server and inside the browser Pyodide runtime bundle.
"""

from collections import OrderedDict
import threading


class ThreadSafeLRU(OrderedDict):
    """Bounded LRU cache: writes and eviction hold a lock; reads don't.

    ``get`` stays the C-level ``OrderedDict.get`` so hits on hot paths add no
    Python frame. Callers refresh recency with ``move_to_end`` guarded by
    ``KeyError``: a concurrent eviction can remove the key between the two
    calls, each of which is atomic on its own.
    """

    def __init__(self, maxsize: int):
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        super().__init__()
        self._maxsize = int(maxsize)
        self._lock = threading.Lock()

    def set(self, key, value) -> None:
        with self._lock:
            OrderedDict.__setitem__(self, key, value)
            self.move_to_end(key)
            while len(self) > self._maxsize:
                self.popitem(last=False)

    __setitem__ = set

    def clear(self) -> None:
        with self._lock:
            OrderedDict.clear(self)
