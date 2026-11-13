import unittest
from news_intent import classify, route
from answer_critic import check, run_loop
from extra_sources import dedupe, keyword_filter

class T(unittest.TestCase):
    def test_classify(self):
        for q, c in [("Verstappen wins grand prix qualifying", "f1"), ("Typhoon forecast Okinawa", "weather"), ("Senate vote on the bill", "politics"),
                     ("Netflix series trailer released", "entertainment"), ("Marine arrested in Okinawa", "crime"), ("hello there", "general"),
                     ("NATO summit talks ceasefire", "diplomacy")]:
            self.assertEqual(classify(q)[0], c, q)
    def test_route_modes(self):
        self.assertEqual(route("Why did the senate vote fail")["mode"], "heavy")
        self.assertEqual(route("Who won the match")["mode"], "light")
        self.assertEqual(route("zzz", llm=lambda p: "sports")["category"], "sports")
    def test_checks(self):
        arts = [dict(source="A", title="x", summary="Police say 12 people were hurt"), dict(source="B", title="y", summary="")]
        prof = dict(need=["Key facts"], verify=["quotes", "numbers", "allegation_flag"])
        good = ("Key facts: police say 12 people were hurt [1][2]. " + "word " * 60)
        self.assertEqual(check(good, arts, prof), [])
        bad = 'He committed it, said "an invented quote that is not there" and 9999 were hurt [7]. ' + "w " * 60
        codes = {i["code"] for i in check(bad, arts, prof)}
        self.assertTrue({"dangling_citation", "unverified_quote", "unsupported_number", "allegation_as_fact", "missing_section"} <= codes, codes)
    def test_loop(self):
        calls = {"c": 0, "s": 0}
        def collect(q, r, extra): calls["c"] += 1; return [dict(source="A", title="t", summary="")] + ([dict(source="B", title="u", summary="")] if extra.get("broaden") else [])
        def synth(q, a, r): calls["s"] += 1; return "Key facts " + ("[1] " if len(a) == 1 else "[1][2] ") + "word " * 70
        rt = dict(mode="heavy", profile=dict(need=["Key facts"], verify=[], days=7))
        ans, arts, tr = run_loop("q", rt, collect, synth, lambda a, i, x: a)
        self.assertEqual(calls["c"], 2); self.assertEqual(len(arts), 2); self.assertEqual(tr[-1]["issues"], [])
        rl = dict(rt, mode="light"); calls.update(c=0, s=0)
        run_loop("q", rl, collect, synth, lambda a, i, x: a); self.assertEqual(calls["c"], 1)
    def test_sources(self):
        self.assertEqual(len(dedupe([dict(url="http://a/x?id=1", title=""), dict(url="http://a/x?id=2", title="")])), 2)
        self.assertEqual(len(dedupe([dict(url="http://a/x?id=1#top", title=""), dict(url="http://a/x?id=1#bottom", title="")])), 1)
        self.assertEqual(len(keyword_filter([dict(title="Okinawa marine", summary=""), dict(title="Cats", summary="")], "Okinawa marine arrest")), 1)
class R(unittest.TestCase):
    def test_reference_failure_is_contained(self):
        import reference_sources as rs
        def boom(q, limit=3): raise OSError("down")
        old = rs.wikipedia, rs.wikidata, rs.internet_archive
        rs.wikipedia = boom; rs.wikidata = lambda q, limit=3: [dict(title="t", url="u1", source="Wikidata", kind="fact", text="x")]; rs.internet_archive = boom
        try:
            out, errs = rs.fetch_reference("q")
        finally:
            rs.wikipedia, rs.wikidata, rs.internet_archive = old
        self.assertEqual(len(out), 1); self.assertIn("boom", errs)

if __name__ == "__main__": unittest.main()
