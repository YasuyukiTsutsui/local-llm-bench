"""期限・容量・優先度つきのキャッシュ。決まりは README.md。"""
import time


class Item:
    def __init__(self, value, expires, priority, size, used):
        self.value = value
        self.expires = expires
        self.priority = priority
        self.size = size
        self.used = used


class Cache:
    def __init__(self, capacity, clock=time.monotonic):
        self.capacity = capacity
        self.clock = clock
        self.items = {}
        self.total = 0
        self.tick = 0

    def put(self, key, value, ttl=None, priority=0, size=1):
        self.tick += 1
        expires = self.clock() + ttl if ttl else None
        self.items[key] = Item(value, expires, priority, size, self.tick)
        self.total += size
        while self.total > self.capacity:
            victim = min(self.items, key=lambda k: self.items[k].used)
            self.total -= self.items.pop(victim).size

    def get(self, key, default=None):
        item = self.items.get(key)
        if item is None:
            return default
        if item.expires and self.clock() > item.expires:
            del self.items[key]
            return default
        return item.value or default

    def delete(self, key):
        if key in self.items:
            del self.items[key]
            return True
        return False

    def purge(self):
        now = self.clock()
        old = [k for k, v in self.items.items() if v.expires and now > v.expires]
        for k in old:
            del self.items[k]
        return len(old)

    def keys(self):
        return list(self.items)

    def __contains__(self, key):
        return key in self.items

    def __len__(self):
        return len(self.items)
