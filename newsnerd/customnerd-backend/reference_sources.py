"""Window 2: free authoritative reference documents for historical context (encyclopedias, not news).
Kept separate from extra_sources.py (window 1, current news). Every call is optional; failures return []."""
import json, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from source_deadlines import collect_ready

UA = {"User-Agent": "newsnerd-reference/0.1"}

def _get(url, timeout=10):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def wikipedia(query, limit=3):
    """Top pages with the lead summary text (REST summary endpoint), not just a snippet."""
    hits = _get("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(dict(action="query", list="search", srsearch=query, srlimit=limit, format="json")))["query"]["search"]
    out = []
    for h in hits:
        t = h["title"]
        try:
            s = _get("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(t.replace(" ", "_")))
            out.append(dict(title=t, url=s.get("content_urls", {}).get("desktop", {}).get("page", ""), source="Wikipedia", kind="encyclopedia", text=s.get("extract", "")))
        except Exception:
            out.append(dict(title=t, url="https://en.wikipedia.org/wiki/" + urllib.parse.quote(t.replace(" ", "_")), source="Wikipedia", kind="encyclopedia", text=h.get("snippet", "")))
    return out

def wikidata(query, limit=3):
    d = _get("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(dict(action="wbsearchentities", search=query, language="en", limit=limit, format="json")))
    return [dict(title=x.get("label", ""), url="https:" + x.get("url", "") if x.get("url", "").startswith("//") else x.get("url", ""), source="Wikidata", kind="fact", text=x.get("description", "")) for x in d.get("search", [])]

def internet_archive(query, limit=3):
    d = _get("https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(dict(q=query, fl="identifier,title,description,year", rows=limit, output="json")))
    return [dict(title=x.get("title", ""), url="https://archive.org/details/" + x["identifier"], source="Internet Archive", kind="document", text=str(x.get("description", ""))[:500]) for x in d["response"]["docs"]]

def fetch_reference(query, timeout=15):
    jobs = {}
    ex = ThreadPoolExecutor(max_workers=3)
    try:
        for fn in (wikipedia, wikidata, internet_archive):
            jobs[ex.submit(fn, query)] = fn.__name__
        out, errs = collect_ready(jobs, timeout)
    finally:
        for future in jobs:
            future.cancel()
        ex.shutdown(wait=False)
    seen, uniq = set(), []
    for a in out:
        if a["url"] and a["url"] not in seen: seen.add(a["url"]); uniq.append(a)
    return uniq, errs
