"""Eligibility can change while a provider request waits. No HTTP/model calls."""
import os
import threading
import unittest
from unittest.mock import patch
import search_providers as sp

class RateError(Exception):
    def __init__(self,code): self.code=code

class WaitRecheckTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        self.p=sp.Provider('fixture',self.request,min_interval=1,fail_limit=2,cooldown=100)
        self.p.last_call=1000
        self.clock=1000
        self.tick=patch.object(sp.time,'time',side_effect=lambda:self.clock)
        self.tick.start()
        self.env=patch.dict(os.environ,{},clear=False);self.env.start()
    def tearDown(self): self.env.stop();self.tick.stop()
    def request(self,q,days=14):
        self.calls.append((q,days))
        if q=='rate':raise RateError(429)
        if q=='failure':raise RuntimeError('offline fixture')
        return [{'title':q,'url':'https://fixture.invalid/'+q}]
    def run_wait(self,change,q='queued',days=14):
        with patch.object(sp.time,'sleep',side_effect=lambda _:change()):
            return self.p.call(q,days)
    def other_request(self,q):
        self.p.min_interval=0
        self.p.last_call=0
        self.p.call(q)
        self.p.min_interval=1
    def test_queued_request_stops_after_actual_429(self):
        result=self.run_wait(lambda:self.other_request('rate'))
        self.assertEqual(result,([], 'skipped'));self.assertEqual(self.calls,[('rate',14)])
    def test_queued_request_stops_after_failure_threshold(self):
        def change():self.other_request('failure');self.other_request('failure')
        self.assertEqual(self.run_wait(change),([], 'skipped'))
        self.assertEqual(len(self.calls),2)
    def test_key_removed_during_wait_prevents_request(self):
        self.p.needs_key='NEWS_TEST_ONLY_KEY';os.environ[self.p.needs_key]='fixture-not-secret'
        self.assertEqual(self.run_wait(lambda:os.environ.pop(self.p.needs_key)),([], 'skipped'))
        self.assertEqual(self.calls,[])
    def test_cache_filled_by_another_waiter_avoids_duplicate(self):
        out=self.run_wait(lambda:self.other_request('same'),q='same')
        self.assertEqual(out[1],'cached');self.assertEqual(self.calls,[('same',14)])
    def test_cache_freshness_uses_time_after_spacing(self):
        self.p.cache[('queued',14)]=(0,[{'title':'expired'}]);self.p.ttl=10
        def change():self.clock=2000;self.p.cache[('queued',14)]=(1995,[{'title':'ready'}])
        self.assertEqual(self.run_wait(change),([{'title':'ready'}],'cached'))
        self.assertEqual(self.calls,[])
    def test_open_breaker_wins_over_cache_filled_during_wait(self):
        def change():
            self.p.cache[('queued',14)]=(1000,[{'title':'ready'}]);self.p.open_until=1100
        self.assertEqual(self.run_wait(change),([], 'skipped'));self.assertEqual(self.calls,[])
    def test_normal_wait_preserves_items_and_days(self):
        out=self.run_wait(lambda:None,days=7)
        self.assertEqual(out[1],'ok');self.assertEqual(self.calls,[('queued',7)])
    def test_expired_breaker_does_not_skip_request(self):
        def change():self.p.open_until=1000;self.clock=1001
        self.assertEqual(self.run_wait(change)[1],'ok');self.assertEqual(len(self.calls),1)
    def test_unrelated_cached_query_does_not_replace_result(self):
        self.assertEqual(self.run_wait(lambda:self.p.cache.update({('other',14):(1000,[{'title':'wrong'}])}))[1],'ok')
        self.assertEqual(self.calls,[('queued',14)])
    def test_different_days_cache_does_not_replace_result(self):
        self.assertEqual(self.run_wait(lambda:self.p.cache.update({('queued',7):(1000,[{'title':'wrong'}])}))[1],'ok')
        self.assertEqual(self.calls,[('queued',14)])
    def test_expired_cache_after_wait_is_not_reused(self):
        def change():self.clock=2000;self.p.cache[('queued',14)]=(1000,[{'title':'expired'}])
        self.assertEqual(self.run_wait(change)[1],'ok');self.assertEqual(len(self.calls),1)
    def test_initial_open_breaker_does_not_wait_or_call(self):
        self.p.open_until=1100
        with patch.object(sp.time,'sleep') as sleeper:
            self.assertEqual(self.p.call('queued'),([], 'skipped'));sleeper.assert_not_called()
        self.assertEqual(self.calls,[])

class ThreadWaitTests(unittest.TestCase):
    setUp=WaitRecheckTests.setUp
    tearDown=WaitRecheckTests.tearDown
    request=WaitRecheckTests.request
    other_request=WaitRecheckTests.other_request
    # Exercise the same interleavings with a real waiting thread, not HTTP.
    def threaded(self,change,q='queued'):
        waiting,release=threading.Event(),threading.Event()
        out=[]
        def sleep(_):
            waiting.set()
            if not release.wait(5):raise AssertionError('fixture waiter was not released')
        with patch.object(sp.time,'sleep',side_effect=sleep):
            worker=threading.Thread(target=lambda:out.append(self.p.call(q)))
            worker.start()
            try:
                self.assertTrue(waiting.wait(5),'fixture never entered spacing wait')
                change()
            finally:
                release.set();worker.join(5)
            self.assertFalse(worker.is_alive())
        self.assertEqual(len(out),1)
        return out[0]
    def test_actual_waiter_observes_429(self):
        self.assertEqual(self.threaded(lambda:self.other_request('rate')),([], 'skipped'))
        self.assertEqual(self.calls,[('rate',14)])
    def test_actual_waiter_observes_revoked_key(self):
        self.p.needs_key='NEWS_TEST_ONLY_KEY';os.environ[self.p.needs_key]='fixture-not-secret'
        self.assertEqual(self.threaded(lambda:os.environ.pop(self.p.needs_key)),([], 'skipped'))
        self.assertEqual(self.calls,[])
    def test_actual_waiter_reuses_completed_same_query(self):
        self.assertEqual(self.threaded(lambda:self.other_request('same'),q='same')[1],'cached')
        self.assertEqual(self.calls,[('same',14)])

if __name__=='__main__':unittest.main()

