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

## Prospective audit and advanced market context

The live dashboard receives authenticated BRTI values (1 Hz and, where available, 5 Hz),
Kalshi orderbook deltas, and public Kraken quotes. Missing authenticated streams are
shown unavailable. Coinbase remains an independently labelled approximation. The
BRTI mean model is experimental and uses Coinbase volatility; it is not a calibrated
model and requires a fresh official partial mean in the final minute. The persistent
`btc_forward_audit_v1` table records at most one snapshot per contract minute before
the outcome, and resolves only using official binary results. No automated orders.

Advanced offline evaluation includes a causal Kalman filter and volatility-regime
features. For depth sequences, run separately with real historical depth in a
database you can read:

```sh
python -m pip install -r requirements-neural-research.txt
python -m backend.btcmarket.neural_research --cache .research-cache/kalshi_v1.jsonl --report neural-report.json
```

The neural study compares LSTM, Transformer, and a DeepLOB-inspired model adapted to
binary depth; it requires real complete depth sequences (no fabricated or future
levels), at least 300 contracts, and a chronological held-out evaluation. No model
is promoted to production. The 10,000-contract collection may require multiple
resumable runs and is not performed on the live trading server.
