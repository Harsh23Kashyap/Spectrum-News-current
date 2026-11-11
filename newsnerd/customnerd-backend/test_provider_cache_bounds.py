"""Bounded cache lifecycle tests. No HTTP or models."""
import unittest
from unittest.mock import patch
import search_providers as sp

class CacheBoundsTests(unittest.TestCase):
    def setUp(self):
        self.clock=1000
        self.calls=[]
        self.timer=patch.object(sp.time,'time',side_effect=lambda:self.clock)
        self.timer.start()
    def tearDown(self): self.timer.stop()
    def provider(self,limit=2,ttl=10,fn=None):
        def request(q,days=14):
            self.calls.append((q,days)); return [{'title':q,'days':days}]
        return sp.Provider('fixture',fn or request,min_interval=0,ttl=ttl,cache_max_entries=limit)
    def test_insert_evicts_oldest(self):
        p=self.provider();p.call('a');p.call('b');p.call('c')
        self.assertEqual(list(p.cache),[('b',14),('c',14)])
    def test_hit_updates_lru_order(self):
        p=self.provider();p.call('a');p.call('b');p.call('a');p.call('c')
        self.assertEqual(list(p.cache),[('a',14),('c',14)])
    def test_evicted_query_fetches_again(self):
        p=self.provider();p.call('a');p.call('b');p.call('c');p.call('a')
        self.assertEqual(self.calls,[('a',14),('b',14),('c',14),('a',14)])
    def test_default_limit_bounds_unique_queries(self):
        p=sp.Provider('fixture',lambda q,days=14:[],min_interval=0)
        for i in range(300):p.call(str(i))
        self.assertEqual(len(p.cache),256)
    def test_expired_unrelated_entries_removed(self):
        p=self.provider(limit=20);p.call('old');self.clock=1011;p.call('new')
        self.assertEqual(list(p.cache),[('new',14)])
    def test_expiration_exact_boundary(self):
        p=self.provider();p.call('a');self.clock=1010;p.call('a')
        self.assertEqual(len(self.calls),2)
    def test_hit_does_not_extend_ttl(self):
        p=self.provider();p.call('a');self.clock=1009;p.call('a');self.clock=1010;p.call('a')
        self.assertEqual(len(self.calls),2)
    def test_zero_limit_disables_cache(self):
        p=self.provider(limit=0);p.call('a');p.call('a')
        self.assertEqual(len(self.calls),2);self.assertEqual(len(p.cache),0)
    def test_negative_limit_disables_cache(self):
        p=self.provider(limit=-2);p.call('a');p.call('a')
        self.assertEqual(len(self.calls),2);self.assertEqual(len(p.cache),0)
    def test_single_entry_capacity(self):
        p=self.provider(limit=1);p.call('a');p.call('b')
        self.assertEqual(list(p.cache),[('b',14)])
    def test_day_windows_use_separate_entries(self):
        p=self.provider(limit=1);p.call('a',7);p.call('a',14)
        self.assertEqual(list(p.cache),[('a',14)])
    def test_empty_success_is_bounded_and_cached(self):
        p=self.provider(limit=1,fn=lambda q,days=14:[])
        self.assertEqual(p.call('a'),([], 'ok'));self.assertEqual(p.call('a'),([], 'cached'))
        p.call('b');self.assertEqual(list(p.cache),[('b',14)])
    def test_failures_do_not_displace_success(self):
        def request(q,days=14):
            if q=='bad':raise ValueError('offline')
            return [{'title':q}]
        p=self.provider(limit=1,fn=request);p.call('a');p.call('bad')
        self.assertEqual(list(p.cache),[('a',14)])
    def test_expired_cache_pruned_on_cached_query(self):
        p=self.provider(limit=3);p.call('a');self.clock=1005;p.call('b');self.clock=1010
        self.assertEqual(p.call('b')[1],'cached');self.assertNotIn(('a',14),p.cache)
    def test_cache_lifetime_starts_on_completion(self):
        def request(q,days=14):self.clock+=20;return [{'title':q}]
        p=self.provider(fn=request);p.call('a')
        self.assertEqual(p.call('a')[1],'cached')
    def test_concurrent_insertions_respect_bound(self):
        from concurrent.futures import ThreadPoolExecutor
        p=self.provider(limit=4)
        with ThreadPoolExecutor(max_workers=8) as ex:list(ex.map(lambda i:p.call(str(i)),range(80)))
        self.assertEqual(len(p.cache),4)

if __name__=='__main__':unittest.main()
