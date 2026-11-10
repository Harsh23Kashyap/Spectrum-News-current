"""Offline collector deadlines with real executors and controlled providers."""
import sys
import threading
import time
import types
import unittest
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

import extra_sources as es
import reference_sources as rs


def article(url, title="Okinawa marine arrest"):
    return dict(title=title, url=url, source="NPR", summary="Okinawa marine arrest")


@contextmanager
def providers(module, slow_names=(), replacements=None):
    release = threading.Event()
    slow_started = threading.Event()
    timer = threading.Timer(0.5, release.set)
    timer.start()
    replacements = replacements or {}
    names = (("bbc_feed", "guardian_feed", "aljazeera", "npr", "wikipedia_search", "newsapi")
             if module is es else ("wikipedia", "wikidata", "internet_archive"))
    def slow(*args, **kwargs):
        slow_started.set()
        release.wait(2)
        return [article("https://example.org/late")]
    try:
        with ExitStack() as stack:
            for name in names:
                fn = replacements.get(name, slow if name in slow_names else lambda *a, **kw: [])
                stack.enter_context(patch.object(module, name, fn))
            fake = types.ModuleType("search_providers")
            fake.search_all = replacements.get("search_all", lambda *a, **kw: ([], {}))
            stack.enter_context(patch.dict(sys.modules, {"search_providers": fake}))
            yield release, slow_started
    finally:
        release.set()
        timer.cancel()


def fail(*args, **kwargs):
    raise OSError("offline provider failure")


class ExtraDeadlineTests(unittest.TestCase):
    def collect(self, **kwargs):
        return es.fetch_all("Okinawa marine", ["world"], timeout=0.03, **kwargs)

    def test_timeout_keeps_fast_articles(self):
        fast = article("https://example.org/fast")
        with providers(es, ["bbc_feed"], {"npr": lambda: [fast]}):
            out, errors = self.collect()
        self.assertEqual(out, [fast])
        self.assertEqual(errors["bbc:world"], "TimeoutError")

    def test_returns_before_slow_worker_finishes(self):
        with providers(es, ["bbc_feed"]) as (release, started):
            before = time.monotonic()
            self.collect()
            elapsed = time.monotonic() - before
            self.assertTrue(started.is_set())
            self.assertFalse(release.is_set())
            self.assertLess(elapsed, 0.25)

    def test_all_slow_returns_empty_with_source_errors(self):
        names = ["bbc_feed", "guardian_feed", "aljazeera", "npr", "wikipedia_search"]
        with providers(es, names):
            out, errors = self.collect()
        self.assertEqual(out, [])
        self.assertEqual(errors["npr"], "TimeoutError")
        self.assertEqual(errors["guardian:world"], "TimeoutError")

    def test_failure_and_timeout_are_separate(self):
        with providers(es, ["bbc_feed"], {"npr": fail}):
            out, errors = self.collect()
        self.assertEqual(out, [])
        self.assertEqual(errors["npr"], "OSError")
        self.assertEqual(errors["bbc:world"], "TimeoutError")

    def test_partial_results_still_deduplicated(self):
        first = article("https://example.org/fast?one")
        second = article("https://example.org/fast?two")
        with providers(es, ["bbc_feed"], {"npr": lambda: [first, second]}):
            out, _ = self.collect()
        self.assertEqual(out, [first])

    def test_fast_paid_provider_and_light_routing_preserved(self):
        calls = []
        fast = article("https://example.org/newsapi")
        def paid(query, key):
            calls.append((query, key))
            return [fast]
        def topic(*args, **kwargs):
            calls.append(kwargs["only"])
            return [], {}
        with providers(es, ["bbc_feed"], {"newsapi": paid, "search_all": topic}):
            out, _ = self.collect(newsapi_key="offline-fixture", heavy=False)
        self.assertEqual(out, [fast])
        self.assertIn(("Okinawa marine", "offline-fixture"), calls)
        self.assertIn(("brave", "bing", "gnews"), calls)

    def test_no_timeout_preserves_complete_results(self):
        fast = article("https://example.org/fast")
        with providers(es, replacements={"npr": lambda: [fast]}):
            out, errors = self.collect()
        self.assertEqual((out, errors), ([fast], {}))

    def test_provider_failure_without_timeout(self):
        with providers(es, replacements={"npr": fail}):
            out, errors = self.collect()
        self.assertEqual((out, errors), ([], {"npr": "OSError"}))

    def test_late_worker_cannot_append_to_returned_results(self):
        with providers(es, ["bbc_feed"]) as (release, _):
            out, errors = self.collect()
            saved = (list(out), dict(errors))
            release.set()
            time.sleep(0.02)
            self.assertEqual((out, errors), saved)
            self.assertEqual(out, [])


class ReferenceDeadlineTests(unittest.TestCase):
    def collect(self):
        return rs.fetch_reference("Okinawa", timeout=0.03)

    def test_returns_before_slow_worker_finishes(self):
        with providers(rs, ["wikipedia"]) as (release, started):
            before = time.monotonic()
            self.collect()
            elapsed = time.monotonic() - before
            self.assertTrue(started.is_set())
            self.assertFalse(release.is_set())
            self.assertLess(elapsed, 0.25)

    def test_partial_results_exclude_late_source(self):
        fast = article("https://example.org/fast")
        with providers(rs, ["wikipedia"], {"wikidata": lambda q: [fast]}):
            out, errors = self.collect()
        self.assertEqual(out, [fast])
        self.assertIn("TimeoutError", errors.values())

    def test_failure_does_not_hide_other_references(self):
        fast = article("https://example.org/fast")
        with providers(rs, replacements={"wikidata": lambda q: [fast], "wikipedia": fail}):
            out, errors = self.collect()
        self.assertEqual(out, [fast])
        self.assertEqual(errors, {"fail": "OSError"})

    def test_duplicate_and_empty_urls_unchanged(self):
        fast = article("https://example.org/fast")
        with providers(rs, replacements={"wikidata": lambda q: [fast, dict(fast), article("")]}):
            out, errors = self.collect()
        self.assertEqual((out, errors), ([fast], {}))

    def test_repeated_calls_do_not_share_late_results(self):
        with providers(rs, ["wikipedia"]):
            first, _ = self.collect()
        with providers(rs):
            second, errors = self.collect()
        self.assertEqual((first, second, errors), ([], [], {}))


class EngineDeadlineTests(unittest.TestCase):
    def test_augment_keeps_fast_relevant_evidence(self):
        import agentic_engine as ae
        original = es.fetch_all
        fast = article("https://example.org/fast")
        def bounded(*args, **kwargs):
            return original(*args, timeout=0.03, **kwargs)
        with providers(es, ["bbc_feed"], {"npr": lambda: [fast]}), \
                patch.dict("os.environ", {"NEWSNERD_AGENTIC": "1"}), \
                patch.object(es, "fetch_all", bounded):
            out, report = ae.augment("Okinawa marine arrest", [])
        self.assertEqual([x["url"] for x in out], [fast["url"]])
        self.assertEqual(report["added"], 1)
        self.assertIn("TimeoutError", report["errors"].values())
        self.assertNotIn("error", report)

    def test_reference_window_uses_fast_results(self):
        import agentic_engine as ae
        original = rs.fetch_reference
        fast = article("https://example.org/reference")
        with providers(rs, ["wikipedia"], {"wikidata": lambda q: [fast]}), \
                patch.dict("os.environ", {"NEWSNERD_AGENTIC": "1"}), \
                patch.object(rs, "fetch_reference", lambda q: original(q, timeout=0.03)):
            out = ae.reference_window("Okinawa")
        self.assertEqual(out, [fast])


if __name__ == "__main__":
    unittest.main()
