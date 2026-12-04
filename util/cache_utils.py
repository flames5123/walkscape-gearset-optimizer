#!/usr/bin/env python3
"""Thread-safe bounded LRU cache helper.

Pure-Python and stdlib-only so it works identically in the multi-threaded web
server and inside the browser Pyodide runtime bundle.
"""

from collections import OrderedDict
import threading


_MISSING = object()


class ThreadSafeLRU:
    """Bounded LRU cache with atomic get/set/evict/clear operations.

    Supports the core dict-like operations callers and tests expect
    (``get``, ``set``, ``clear``, ``__len__``, ``__contains__``,
    ``__getitem__``, ``__setitem__``) under a single lock so concurrent
    ``get`` + ``move_to_end`` / ``popitem`` cannot race and raise ``KeyError``.
    """

    __slots__ = ("_data", "_maxsize", "_lock")

    def __init__(self, maxsize: int):
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        self._data = OrderedDict()
        self._maxsize = int(maxsize)
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            val = self._data.get(key, _MISSING)
            if val is _MISSING:
                return default
            self._data.move_to_end(key)
            return val

    def set(self, key, value) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self._maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def __contains__(self, key) -> bool:
        with self._lock:
            return key in self._data

    def __getitem__(self, key):
        with self._lock:
            val = self._data[key]
            self._data.move_to_end(key)
            return val

    def __setitem__(self, key, value) -> None:
        self.set(key, value)
