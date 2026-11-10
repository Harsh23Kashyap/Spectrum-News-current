# Recheck providers after a spacing wait

A request may wait while another request opens the provider's circuit breaker,
removes its configured key, or fills the same query's cache. Check those states
again before starting the provider call. This avoids a queued request using a
stale eligibility decision or repeating a result that is already cached.

This does not cancel an HTTP request already in flight or impose a global
concurrency/spending cap. The final eligibility check and HTTP call are not an
atomic transaction. Existing spacing reservations, provider selection, return
statuses and cache keys stay unchanged.

Offline checks from `newsnerd/customnerd-backend`:

```sh
python -B -m unittest -v test_provider_wait_recheck
python -B -m unittest -v test_provider_wait_recheck test_engine_agentic test_agentic_engine test_evidence_quality test_search_providers test_news_overview
```

The 15 added tests include three real waiting-thread cases. On main 338085a,
9 fail and 6 pass. With the fix, all 15 pass in 20 repeats (300 checks), the
focused selection passes 58 tests, and the repository-root suite passes 8.

Broader discovery is not clean. A socket-blocked comparison of the same 123
checks gives 12 failures/17 errors on main and 3 failures/the same 17 errors
with this fix. All 9 removed failures are the added regressions. The remaining
failures/errors include missing dependencies and existing module-stub collisions;
this change does not fix or waive them. No live provider/model calls were used
to qualify this patch.
