import time


class TTLCache:
    def __init__(self, ttl: int = 3600, max_items: int = 200):
        self.ttl, self.max_items = ttl, max_items
        self._store: dict = {}

    def get(self, key):
        """Return a cached value if present and unexpired, otherwise ``None``.

        Args:
            key: Cache lookup key.

        Returns:
            The cached value or ``None``.
        """
        entry = self._store.get(key)
        if entry and time.time() - entry[0] < self.ttl:
            return entry[1]
        self._store.pop(key, None)
        return None

    def set(self, key, value):
        """Store a value in the cache, evicting the oldest entry if full.

        Args:
            key: Cache key.
            value: Value to cache.
        """
        if len(self._store) >= self.max_items:
            self._store.pop(min(self._store, key=lambda cache_key: self._store[cache_key][0]), None)
        self._store[key] = (time.time(), value)
