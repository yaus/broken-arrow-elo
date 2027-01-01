"""Session-local admission, response cache and anonymous provider counters."""
from collections import OrderedDict
from copy import deepcopy
import json
import threading
import time
from urllib.parse import urlsplit

import search_control


class NetworkPolicy:
    def __init__(self):
        self.offline = False
        self.lock = threading.Lock()
        self.stripes = [threading.Lock() for _ in range(64)]
        self.next_start = {}
        self.cache = OrderedDict()
        self.counters = {}

    @staticmethod
    def provider(url):
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise ValueError("Statistics require HTTPS")
        host = parts.netloc
        if host in ("bot.batrace.top", "dash.batrace.top", "app.batrace.top"):
            return "BATrace"
        if host == "battlegroup.website":
            return "BattleGroup"
        if host in ("api.brokenarrowgame.tech", "s3.brokenarrowgame.tech"):
            return "Broken Arrow"
        raise ValueError("Unknown statistics provider")

    def wait(self, provider, error):
        while True:
            search_control.checkpoint()
            with self.lock:
                if self.offline:
                    raise error("Offline mode")
                now = time.monotonic()
                delay = self.next_start.get(provider, 0) - now
                if delay <= 0:
                    self.next_start[provider] = now + 1
                    return
                if delay > 1.01:
                    raise error(provider + " is rate-limited. Try again later.")
            search_control.sleep(delay)

    def cooldown(self, url, seconds):
        key = self.provider(url)
        with self.lock:
            self.next_start[key] = max(self.next_start.get(key, 0), time.monotonic() + seconds)

    def run(self, client, url, headers, data, error):
        if self.offline:
            raise error("Offline mode")
        provider = self.provider(url)
        cacheable = not headers and data is None and "/fights/" not in url
        with self.stripes[hash(url) % len(self.stripes)]:
            with self.lock:
                stats = self.counters.setdefault(provider, dict(requests=0, failures=0, hits=0))
                now = time.monotonic()
                while self.cache and next(iter(self.cache.values()))[0] <= now:
                    self.cache.popitem(last=False)
                if cacheable and url in self.cache:
                    stats["hits"] += 1
                    _, value, client.received_at = self.cache[url]
                    return deepcopy(value)
            self.wait(provider, error)
            with self.lock:
                stats["requests"] += 1
            try:
                result = client.fetch(url, headers, data)
            except search_control.SearchCancelled:
                raise
            except Exception:
                with self.lock:
                    stats["failures"] += 1
                raise
            empty_history = provider == "BATrace" and isinstance(result, dict) and result.get("matches") == []
            if cacheable and result and not empty_history and len(json.dumps(result)) <= 256000:
                with self.lock:
                    self.cache[url] = (time.monotonic() + 900, deepcopy(result), client.received_at)
                    while len(self.cache) > 128:
                        self.cache.popitem(last=False)
            return result
