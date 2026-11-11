"""Search provider layer: every topic-search source goes through here so one flaky or rate-limited source cannot break an answer.
Per provider: minimum spacing between calls, an in-memory cache, and a circuit breaker (opens after repeated failures or a 429,
closes again after a cool-down). Authenticated providers (Brave, Tavily) are used only when their key is set in the environment."""
import os, time, threading, json, urllib.parse, urllib.request
from collections import OrderedDict

_lock = threading.Lock()


class Provider:
    def __init__(self, name, fn, min_interval=1.0, ttl=600, fail_limit=3, cooldown=300, needs_key=None, cache_max_entries=256):
        self.name, self.fn, self.min_interval, self.ttl = name, fn, min_interval, ttl
        self.fail_limit, self.cooldown, self.needs_key = fail_limit, cooldown, needs_key
        self.cache, self.fails, self.open_until, self.last_call = OrderedDict(), 0, 0.0, 0.0
        self.cache_max_entries = max(0, int(cache_max_entries))
        self._cache_lock = threading.Lock()

    def _cache_hit(self, key, now):
        with self._cache_lock:
            self._prune_cache(now)
            hit = self.cache.get(key)
            if hit is not None:
                self.cache.move_to_end(key)
            return hit

    def _prune_cache(self, now):
        # Called only while holding _cache_lock. Hits do not renew TTL.
        for key, (stored_at, _) in list(self.cache.items()):
            if now - stored_at >= self.ttl:
                del self.cache[key]

    def _cache_store(self, key, items):
        with self._cache_lock:
            completed_at = time.time()
            self._prune_cache(completed_at)
            if self.cache_max_entries == 0 or self.ttl <= 0:
                return
            self.cache[key] = (completed_at, items)
            self.cache.move_to_end(key)
            while len(self.cache) > self.cache_max_entries:
                self.cache.popitem(last=False)

    def available(self, now=None):
        now = now or time.time()
        return (not self.needs_key or os.environ.get(self.needs_key)) and now >= self.open_until

    def call(self, query, days=14, now=None):
        """Returns (items, status) where status is ok, cached, skipped or error:<Name>. Never raises."""
        now = now or time.time()
        if not self.available(now):
            return [], "skipped"
        key = (query, days)
        hit = self._cache_hit(key, now)
        if hit is not None:
            return hit[1], "cached"
        with _lock:
            wait = self.min_interval - (time.time() - self.last_call)
            self.last_call = time.time() + max(wait, 0)
        if wait > 0:
            time.sleep(wait)
        # A concurrent request can open the breaker, remove a key, or fill the
        # cache while this request is waiting for its reserved start time.
        resumed_at = time.time()
        if not self.available(resumed_at):
            return [], "skipped"
        hit = self._cache_hit(key, resumed_at)
        if hit is not None:
            return hit[1], "cached"
        try:
            items = self.fn(query, days=days) or []
            self.fails = 0
            self._cache_store(key, items)
            return items, "ok"
        except Exception as e:
            self.fails += 1
            code = getattr(e, "code", None)
            if code == 429 or self.fails >= self.fail_limit:
                self.open_until = time.time() + self.cooldown
                self.fails = 0
            return [], "error:%s" % type(e).__name__


def _brave(query, days=14, **kw):
    u = "https://api.search.brave.com/res/v1/news/search?" + urllib.parse.urlencode(dict(q=query, count=15, freshness="pw" if days <= 7 else "pm"))
    r = urllib.request.Request(u, headers={"X-Subscription-Token": os.environ["BRAVE_API_KEY"], "Accept": "application/json"})
    d = json.loads(urllib.request.urlopen(r, timeout=10).read())
    return [dict(title=x.get("title", ""), url=x.get("url", ""), source=(x.get("meta_url") or {}).get("hostname", "Brave"),
                 published=x.get("page_age", ""), summary=(x.get("description") or "")[:400]) for x in d.get("results", [])]


def build(extra_sources):
    """The registry. RSS providers get spacing and a breaker; paid ones are skipped without a key."""
    return [
        Provider("brave", _brave, min_interval=1.0, needs_key="BRAVE_API_KEY"),
        Provider("gnews", lambda q, days=14: extra_sources.gnews_search(q, days), min_interval=2.0),
        Provider("bing", lambda q, days=14: extra_sources.bing_news(q), min_interval=2.0),
        Provider("gdelt", lambda q, days=14: extra_sources.gdelt(q, days), min_interval=6.0, cooldown=900),
    ]


_PROVIDERS = None


def providers(extra_sources):
    global _PROVIDERS
    if _PROVIDERS is None:
        _PROVIDERS = build(extra_sources)
    return _PROVIDERS


def search_all(extra_sources, query, days=14, only=None):
    """Run every available provider in parallel. Returns (items, statuses)."""
    from concurrent.futures import ThreadPoolExecutor
    ps = [p for p in providers(extra_sources) if not only or p.name in only]
    with ThreadPoolExecutor(max_workers=max(len(ps), 1)) as ex:
        res = list(ex.map(lambda p: p.call(query, days), ps))
    items = [i for r, _ in res for i in r]
    return items, {p.name: s for p, (_, s) in zip(ps, res)}
