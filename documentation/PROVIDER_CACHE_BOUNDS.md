# Bounded provider result cache

Provider caches formerly retained every unique successful query until process exit. TTL prevented reuse of expired results but did not remove unrelated expired entries. A long-lived process could therefore accumulate unbounded entry counts.

Each provider now keeps at most 256 successful query/day-window entries by default, evicting the least recently used entry. Set `cache_max_entries` on a Provider to choose a different entry count; zero or negative disables storage. Empty successful results still count as entries. Exceptions are not cached. This is an entry bound, not a byte or process-memory bound: individual result sizes are unchanged.

Lookups and insertions prune expired entries under a per-provider cache lock. The lock covers only in-memory cache bookkeeping, not provider calls or spacing waits. TTL starts when a successful result completes; cache hits update recency but do not extend TTL. Expiry sweeps scan up to the configured entry limit. Cache keys, statuses, breaker rules, provider selection and spacing policy remain unchanged. This adds neither in-flight request coalescing nor a global spending/concurrency cap.

Prepared on exact unmerged fork PR2 head b9f4c5e394b346501d7531b424b8195648b3ede0; no changes to that branch. This is a fork-only stacked draft in Harsh23Kashyap/Spectrum-News-current targeting fix/provider-wait-recheck, not an upstream or deployed change. It does not include PR1. Nothing is merged.

Offline qualification:
- 16 new cache lifecycle tests fail on the PR2 base and pass with the feature. Most use the new constructor option, which is absent on the base; the default-capacity test separately demonstrates the old unbounded entry behavior.
- The related provider/agentic/evidence/overview selection passes 74 tests, including all 15 prior wait-recheck tests. Twenty repeats pass 320 new-case checks; a deterministic independent LRU/TTL oracle passes 10,000 operations across capacities 0, 1, 4 and 16.
- Repository-root selection passes 8 tests plus 6 subtests.
- Broader backend discovery is not clean: with `--continue-on-collection-errors --ignore=test_adaptive_prefilter.py`, the same comparison is 21 failures/139 passes/5 collection errors on the base, versus 5 failures/155 passes/the same 5 errors with the feature, plus 15 passing subtests on each. The 16 removed failures are the new tests. Remaining light/heavy/reference-window failures and collection/dependency problems are not fixed or waived.
- An unrestricted discovery attempt stops at collection errors. Adding backend PYTHONPATH reaches an existing import-time sys.exit in test_adaptive_prefilter.py, which is why that module is excluded in the comparison above. These are limits, not full-suite success.

External sockets blocked in all qualification runs. No live provider/model calls, paid runs, merge, deployment, answer-quality or measured-memory-savings claim.
