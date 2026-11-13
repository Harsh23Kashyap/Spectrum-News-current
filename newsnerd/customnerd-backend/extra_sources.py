"""Extra free news sources, fetched in parallel. Each returns [{title,url,source,published,summary}]. Failures are skipped, never fatal."""
import re, json, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = {"User-Agent": "Mozilla/5.0 newsnerd"}
BBC = {"world": "world", "business": "business", "technology": "technology", "science": "science_and_environment",
       "health": "health", "entertainment": "entertainment_and_arts", "sports": None, "nation": "uk", "politics": "politics"}
GUARDIAN = {"world": "world", "business": "business", "technology": "technology", "science": "science", "health": "society", "entertainment": "culture", "sports": "sport", "nation": "us-news", "politics": "politics"}

def _get(url, timeout=10):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()

def _rss(url, source, timeout=10):
    root = ET.fromstring(_get(url, timeout)); out = []
    for it in root.iter("item"):
        g = lambda t: (it.findtext(t) or "").strip()
        out.append(dict(title=g("title"), url=g("link"), source=source, published=g("pubDate"), summary=g("description")[:400]))
    return out

def bbc_feed(feed, **kw):
    slug = BBC.get(feed)
    if feed == "sports": return _rss("https://feeds.bbci.co.uk/sport/rss.xml", "BBC Sport")
    return _rss("https://feeds.bbci.co.uk/news/%s/rss.xml" % (slug + "" if slug else "world"), "BBC News")

def guardian_feed(feed, **kw):
    return _rss("https://www.theguardian.com/%s/rss" % GUARDIAN.get(feed, "world"), "The Guardian")

def aljazeera(feed="world", **kw):
    return _rss("https://www.aljazeera.com/xml/rss/all.xml", "Al Jazeera")

def npr(feed="world", **kw):
    return _rss("https://feeds.npr.org/1001/rss.xml", "NPR")

def wikipedia_search(query, limit=5, **kw):
    u = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(dict(action="query", list="search", srsearch=query, srlimit=limit, format="json"))
    d = json.loads(_get(u))
    return [dict(title=x["title"], url="https://en.wikipedia.org/wiki/" + urllib.parse.quote(x["title"].replace(" ", "_")), source="Wikipedia", published="", summary=x.get("snippet", "")) for x in d["query"]["search"]]

def gdelt(query, days=14, limit=15, **kw):
    """Free, but rate limited to one call per 5 seconds, so it is called at most once per question."""
    u = "https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode(dict(query=query, mode="artlist", maxrecords=limit, format="json", timespan="%dd" % days))
    d = json.loads(_get(u, 12))
    return [dict(title=a.get("title", ""), url=a.get("url", ""), source=a.get("domain", "GDELT"), published=a.get("seendate", ""), summary="") for a in d.get("articles", [])]

def newsapi(query, key=None, **kw):
    """Paid tier is worth it here: it adds full-text search across 150k outlets. Skipped without a key."""
    if not key: return []
    d = json.loads(_get("https://newsapi.org/v2/everything?" + urllib.parse.urlencode(dict(q=query, pageSize=20, sortBy="relevancy", apiKey=key))))
    return [dict(title=a["title"], url=a["url"], source=a["source"]["name"], published=a["publishedAt"], summary=(a.get("description") or "")[:400]) for a in d.get("articles", [])]

def gnews_search(query, days=14, **kw):
    """Topic-targeted free search (Google News RSS). Gives thin-source topics articles the generic feeds do not carry."""
    u = "https://news.google.com/rss/search?" + urllib.parse.urlencode(dict(q="%s when:%dd" % (query, days), hl="en-US", gl="US", ceid="US:en"))
    out = _rss(u, "Google News")
    for a in out:
        m = re.search(r"\s-\s([^-]+)$", a["title"])
        if m: a["source"] = m.group(1).strip()
        a["summary"] = ""
    return out[:15]

def bing_news(query, **kw):
    u = "https://www.bing.com/news/search?" + urllib.parse.urlencode(dict(q=query, format="rss"))
    items = _rss(u, "Bing News")[:15]
    try:
        from fulltext import unwrap_bing
        for it in items:
            for k in ("link", "url"):
                if isinstance(it, dict) and it.get(k):
                    it[k] = unwrap_bing(it[k])
    except Exception:
        pass
    return items

def fetch_all(query, feeds, days=14, newsapi_key=None, timeout=20, heavy=True):
    jobs = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for f in feeds:
            jobs[ex.submit(bbc_feed, f)] = "bbc:" + f
            jobs[ex.submit(guardian_feed, f)] = "guardian:" + f
        jobs[ex.submit(aljazeera)] = "aljazeera"; jobs[ex.submit(npr)] = "npr"
        jobs[ex.submit(wikipedia_search, query)] = "wikipedia"
        import search_providers, sys  # topic search goes through the provider layer (spacing, cache, circuit breaker)
        jobs[ex.submit(lambda: search_providers.search_all(sys.modules[__name__], query, days, only=None if heavy else ("brave", "bing", "gnews"))[0])] = "topic-search"
        if newsapi_key: jobs[ex.submit(newsapi, query, newsapi_key)] = "newsapi"
        got, errs = [], {}
        for fu in as_completed(jobs, timeout=timeout):
            try: got += fu.result()
            except Exception as e: errs[jobs[fu]] = type(e).__name__
    return dedupe(got), errs

def dedupe(items):
    seen, out = set(), []
    for a in items:
        url = a.get("url")
        if url:
            try:
                parts = urllib.parse.urlsplit(url)
                # Queries may identify an article; paths and values are case-sensitive.
                k = urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(),
                                             parts.path, parts.query, ""))
            except ValueError:
                k = url.split("#", 1)[0]
        else:
            k = a.get("title", "").lower()
        if k and k not in seen: seen.add(k); out.append(a)
    return out

def keyword_filter(items, query, min_hits=1):
    toks = [t for t in query.lower().split() if len(t) > 3]
    return [a for a in items if sum(t in (a["title"] + " " + a.get("summary", "")).lower() for t in toks) >= min_hits]


STOP = set("over about after with from that this have been were will into says said what when where which their they them than then also more most news latest".split())

def focused_filter(items, query, min_hits=2, generic_share=0.08):
    """Keep items matching at least `min_hits` distinctive query words. A word is generic (ignored) if it appears in more than
    `generic_share` of all fetched items, e.g. 'arrested' in a crime-heavy feed. Falls back to [] if the query has no distinctive words."""
    toks = [t for t in dict.fromkeys(re.findall(r"[a-z0-9]{4,}", query.lower())) if t not in STOP]
    texts = [(a.get("title", "") + " " + a.get("summary", "")).lower() for a in items]
    n = max(len(items), 1)
    rare = [t for t in toks if n < 30 or sum(t[:5] in x for x in texts) / n <= generic_share]
    if not rare:
        return []
    need = min(min_hits, len(rare))
    return [a for a, x in zip(items, texts) if sum(t[:5] in x for t in rare) >= need]

