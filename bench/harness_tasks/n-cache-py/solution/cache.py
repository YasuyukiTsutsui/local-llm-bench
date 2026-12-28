"""期限・容量・優先度つきのキャッシュ。決まりは README.md。"""
import time


class Item:
    def __init__(self, value, expires, priority, size, used):
        self.value = value
        self.expires = expires
        self.priority = priority
        self.size = size
        self.used = used


def _positive(n):
    return type(n) is int and n >= 1


class Cache:
    def __init__(self, capacity, clock=time.monotonic, on_evict=None):
        if not _positive(capacity):
            raise ValueError("capacity")
        self.capacity = capacity
        self.clock = clock
        self.on_evict = on_evict
        self.items = {}
        self.total = 0
        self.tick = 0
        self.counts = {"hits": 0, "misses": 0, "evictions": 0, "expirations": 0}

    def _remove(self, key):
        item = self.items.pop(key)
        self.total -= item.size
        return item

    def _drop(self, key, reason):
        item = self._remove(key)
        self.counts["evictions" if reason == "capacity" else "expirations"] += 1
        if self.on_evict:
            self.on_evict(key, item.value, reason)

    def _expire(self):
        now = self.clock()
        old = [k for k, v in self.items.items() if v.expires is not None and now >= v.expires]
        n = 0
        for k in old:
            if k in self.items:
                self._drop(k, "expired")
                n += 1
        return n

    def _order(self):
        return sorted(self.items, key=lambda k: (self.items[k].priority, self.items[k].used))

    def _expiry(self, ttl):
        if ttl is not None and ttl <= 0:
            raise ValueError("ttl")
        return None if ttl is None else self.clock() + ttl

    def _use(self, item):
        self.tick += 1
        item.used = self.tick

    def put(self, key, value, ttl=None, priority=0, size=1):
        self._expire()
        expires = self._expiry(ttl)
        if not _positive(size) or size > self.capacity:
            raise ValueError("size")
        if key in self.items:
            self._remove(key)
        while self.total + size > self.capacity:
            self._drop(self._order()[0], "capacity")
        self.tick += 1
        self.items[key] = Item(value, expires, priority, size, self.tick)
        self.total += size

    def get(self, key, default=None):
        self._expire()
        item = self.items.get(key)
        if item is None:
            self.counts["misses"] += 1
            return default
        self.counts["hits"] += 1
        self._use(item)
        return item.value

    def get_or_load(self, key, loader, ttl=None, priority=0, size=1):
        self._expire()
        item = self.items.get(key)
        if item is not None:
            self.counts["hits"] += 1
            self._use(item)
            return item.value
        self.counts["misses"] += 1
        value = loader()
        self.put(key, value, ttl, priority, size)
        return value

    def delete(self, key):
        self._expire()
        if key in self.items:
            self._remove(key)
            return True
        return False

    def touch(self, key, ttl):
        self._expire()
        expires = self._expiry(ttl)
        if key not in self.items:
            return False
        self.items[key].expires = expires
        return True

    def resize(self, capacity):
        self._expire()
        if not _positive(capacity):
            raise ValueError("capacity")
        self.capacity = capacity
        for k in [k for k in self._order() if self.items[k].size > capacity]:
            self._drop(k, "capacity")
        while self.total > capacity:
            self._drop(self._order()[0], "capacity")

    def purge(self):
        return self._expire()

    def keys(self):
        self._expire()
        return self._order()

    def stats(self):
        self._expire()
        return {**self.counts, "size": self.total}

    def __contains__(self, key):
        self._expire()
        return key in self.items

    def __len__(self):
        self._expire()
        return len(self.items)
