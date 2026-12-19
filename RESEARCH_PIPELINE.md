# BTC 15-minute contract research (simulation only)

The research pipeline is independent of the production model and execution
services. It does not submit orders, change flags or select wagers. The
dashboard reads a static, versioned evaluation report, not a live trading signal.

## Reproducible run

Install research dependencies in a separate environment:

```sh
python -m pip install -r requirements-research.txt
python -m backend.btcmarket.research_model --contracts 10000 --fetch-coinbase
```

The downloader caches completed market observations and Coinbase candles under
`.research-cache/` (local only). It supports resumable recent and historical API
pagination, capped batches, rate-limit backoff, and 1/5/10 minute decision points.
The requested count is a target, not a guarantee of provider coverage. Missing
candles/official settlement times are excluded, and actual counts are reported.

To include real historical order-book depth from a database you have permission
to read, add `--db-depth` (read-only) or provide a CSV with `--depth-csv`.
The CSV must contain ticker, timestamp (Unix seconds), book_imbalance,
yes_bid_depth_log, no_bid_depth_log. Optional `--btc-csv` accepts completed
Coinbase 1-minute candles (closed_at Unix seconds, close).
Do not fabricate depth or treat Coinbase price as the official Kalshi BRTI value.

The tournament uses shared chronological ticker splits with settlement-time
purging, selecting on validation Brier loss, and reports each candidate's held-out
accuracy, Brier and log loss. Test-period comparisons here are retrospective;
a subsequent independent forward holdout is required before claiming durable
improvement. The net-cost diagnostic uses a hypothetical one-contract payout
against the archived ask plus estimated fees, with an extra 2-cent stress.
It does not model fill availability, execution latency or actual account returns.

The generated artifact is `backend/btcmarket/artifacts/research_report_v1.json`;
`/api/btc/research-report` only serves this report. The production model remains
unchanged until a separate, independently validated promotion.
