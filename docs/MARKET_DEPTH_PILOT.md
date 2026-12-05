> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-14  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).

> **ARCHIWUM — ZAKOŃCZONY PILOTAŻ / NIE URUCHAMIAĆ PONOWNIE**  
> Materiał historyczny z zakończonego pilotażu market-depth. Decyzja dotycząca zmian produkcyjnych: **NO-GO**. Nie uruchamiać ponownie tego runbooka ani nie wznawiać zbierania danych na jego podstawie. Bieżący werdykt i ograniczenia opisuje [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).

# Market-depth pilot: runbook and interpretation

## Purpose

Collect hourly, read-only IdleClans market snapshots for a bounded 24-hour window, then evaluate whether the experimental candidate shortlist has a later sampled bid book that could fully absorb quantities 1, 5, or 10 at a positive net PnL after seller tax.

This is a research pilot. It does not place orders, notify Discord, write SQLite, alter scanner state, change cron, or connect to the VPS.

## Scheduled window

The workflow is scheduled at minute 17 of every UTC hour. The planned pilot window is:

- Start: 2026-10-27T21:17:00Z
- End: 2026-10-28T21:17:00Z

The end capture is allowed a 20-minute runner/scheduler delay. Runs outside the bounded window are skipped. Scheduled workflows must be present on the default branch (main) before the scheduled event can run.

## Each hourly capture

The workflow calls tools/capture_market_depth_snapshot.py with GET-only requests. It captures five shared endpoints (market settings, item metadata, latest prices, 1-day summary, 7-day history), and full order books for up to 20 current legacy-ranked candidates plus forced item IDs 946,367,446,54,226.

Every run uploads the generated snapshot, raw response JSONs, manifest, hashes, and diagnostic ZIP as a GitHub Actions artifact with 14-day retention. A failed capture still attempts to upload partial diagnostic material. A run with core endpoint failure is marked failed; it must not be counted as a complete snapshot.

## Run analyzer after collection

Download the artifacts from the workflow runs and extract them into one directory, for example ./pilot-artifacts/. Then, in a checkout of this branch or main, run:

    python -m pip install requests python-dotenv
    python tools/analyze_market_depth_pilot.py --input ./pilot-artifacts --output-dir ./pilot-report

The analyzer reads extracted artifact directories, snapshot JSON files, and capture/artifact ZIPs. It writes:

- market_depth_pilot_report.md: concise summary by quantity and limitations.
- market_depth_pilot_report.json: machine-readable summary and per-entry outcomes.
- market_depth_pilot_trades.csv: row-level candidate/quantity outcomes.
- market_depth_pilot_rank_comparison.csv: per-snapshot legacy versus experimental rank comparison.

Do not add downloaded artifacts, raw market data, reports, or runtime files to Git.

## Cohort and execution semantics

The analyzer forms hypothetical entry cohorts only from candidate snapshots in the first 12 hours after the first snapshot. It uses later snapshots as the 12-hour exit observation window. Any cohort whose full 12-hour window is not covered by the last usable timestamp is marked censored and excluded from the mature-cohort success-rate denominator. It ranks each entry snapshot using the existing experimental conservative future-reference shortlist, then simulates a complete purchase through ask levels. For later observations of the same item within 12 hours, it simulates a complete sale into bid levels and applies the tax from that exit snapshot.

A row is profitable_exit_observed_within_12h only when a later sampled bid book fully fills the quantity and net proceeds exceed the simulated entry cost. Missing future books are marked unknown, not as failed sales. Incomplete entry or exit depth never produces a fabricated full-fill PnL.

The measurements are sampled observations, not actual execution results. A candidate may leave the captured top-20 and therefore have no later depth observation. Entries repeat across snapshots and are not statistically independent.

## Minimum review before expansion

Review all of the following before extending the data collection to 7–14 days:

1. How many of the up-to-25 planned hourly captures produced complete snapshots, and how many had timestamp/HTTP/payload errors?
2. Are timestamp spans within 30 seconds, and are successful depth captures reasonably stable across runs?
3. By quantity, what fraction of candidates had enough captured ask depth for a complete entry?
4. Among fully-filled entry cohorts with a complete 12-hour observation window, how often was a full, positive after-tax exit observed within 12 hours?
5. How many entries had no future book observation or insufficient exit depth? Treat these as coverage limitations, not as losses.
6. Compare the experimental shortlist with the unchanged baseline ranking on identical snapshots. Do not change production ranking from a single 24-hour pilot.

A result should not be called validated unless coverage is sufficient, results are not driven by a handful of repeated items, and the observed outcomes are stable across time and quantity.
