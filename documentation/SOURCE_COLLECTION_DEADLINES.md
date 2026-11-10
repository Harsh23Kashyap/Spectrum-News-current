# Source collection deadlines

The agentic news and reference collectors now keep results available at their collection deadline. A slow source is reported as `TimeoutError` instead of discarding successful news results or waiting for every worker when leaving the executor.

The change applies to `extra_sources.fetch_all` and `reference_sources.fetch_reference`. Existing source selection, per-source HTTP timeouts, filtering and URL deduplication are unchanged. Unfinished source names appear in the returned errors dictionary.

A collection deadline is not cancellation of an HTTP request. Queued futures are cancelled. Python cannot interrupt a running thread, so an already-running provider can continue until its own I/O timeout. Its late result cannot change the returned article list. This does not impose a process-wide concurrency or spending cap, or make a full answer finish within the collection timeout.

## Offline checks

From `newsnerd/customnerd-backend`:

```sh
python -m unittest -v test_source_deadlines
python -m unittest -v test_source_deadlines test_engine_agentic test_agentic_engine test_evidence_quality test_search_providers test_news_overview
```

The 16 new tests use real executors and controlled providers, with no network or model calls. They cover partial news and reference results, deadline return before a slow worker finishes, separate failure and timeout errors, deduplication, light routing and optional NewsAPI argument forwarding, late-result isolation, repeated requests, and both agentic entry points.

On main `338085adbad5bd351b2b44e7ba44a954b85a168b`, the same tests produced 6 passes, 3 failures and 7 errors. With the change, all 16 pass. Twenty repeat runs passed all 320 checks. The broader command above passes 59 tests, and the repository-root Python suite passes 8 tests. These are local regression results, not hosted latency measurements or news-quality evaluations.
