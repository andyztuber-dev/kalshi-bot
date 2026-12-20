# Coinbase V5 comparison

Open `/dashboard/?asset=v5` or GET `/api/v5/status`. The worker is supervised by the
API and runs independently of browser sessions. It accepts no commands and has
no broker client. The only existing database queries are SELECTs on
`btc_candles` and `btc_hybrid_predictions`. Its own journal and a small JSON status
snapshot live under `V5_HOME` (default `/data/coinbase-v5` on Railway).

## Evaluation protocol

- Each new UTC quarter hour has a 60 s issue deadline. Use only completed BTC-USD
  candles, with the last close exactly on the boundary. At least the most recent
  241 consecutive minutes must be present for primary V5. A missed signal is
  never reconstructed.
- The published Coinbase hybrid is read after saving V5. Pair only the same time,
  horizon and reference price. Resolve both against the Coinbase minute candle
  ending at 900 s. Ties count as down. Missing or mismatched baselines are counted
  separately. The first 500 completed pairs stay fixed. No automatic promotion.
- V5 averages balanced CatBoost and LightGBM scores, with past volatility terciles
  and exponentially weighted risks. Scores determine direction and are not
  calibrated probabilities. Confidence uses only previous settled V5 calls in the
  same direction and agreement group (disagreement, agreement within five points
  of 50%, or stronger agreement). At least 100 such results and a Wilson 95%
  lower bound above 50% are needed for the favorable label. This is descriptive
  since consecutive intervals may be dependent.
- A single unbalanced CatBoost and a 30/365-day mix run independently. The latter
  combines a year-long logistic regression with a 30-day blend of refitted
  models. Its history is collected from Coinbase in the background.
- The DeepLOB variant uses 32 pre-open snapshots of both sides of the top 10
  Coinbase levels. The first training requires 1,000 complete, labeled sequences.
  It uses the oldest 80% for training and the final 20% for initial screening.
  A separate prospective signal is allowed only if Brier loss beats 0.25 and
  the training frequency baseline. Its counts start separately and compare
  only against the same hybrid periods. Book data never change the fixed V5.
  The production CPU wheel targets Linux x86-64 Python 3.12. On other hosts
  install the compatible PyTorch CPU package before depth training.
- Historical model tests and prospective counts are distinct. Price direction
  does not estimate net returns or the settlement of any prediction market.

## Tests

Run `python -m unittest discover -s tests -p 'test_v5.py'` in the repo root.
Use a temporary V5_HOME and an isolated test database for local integration checks.

## Coinbase outage recovery

- The fixed hybrid and V5 read BTC-USD only. If Advanced Trade misses a required
  minute, Coinbase Exchange can supply that exact bar. The data check rejects
  open, off-grid, non-finite, invalid OHLC and zero-volume bars. A genuine halt
  stays a gap. Neither forecast interpolates prices or shifts the reference.
- The coverage object on /api/v5/status is a minute-by-minute data check,
  independent of the forecast deadline. The hybrid needs the last 60 minutes,
  V5 the last 241. Times are conditional on uninterrupted data and round up to
  the next valid quarter hour. A worker restart can train at the last complete
  cutoff with the existing two-day limit. Historical gaps are excluded.
- A saved call without its exact closing minute after five minutes appears as
  no_close, excluded from pending and from scored calls. Checks continue at a
  reduced frequency. Only a real, exact later publication can resolve it.
  The stored prediction, issue time and starting price are never rewritten.
- The direction audit prefers fixed observations, keeping legacy rolling
  observations separate. The 500-pair inclusion rules are unchanged.

## Experimental 60-minute fallback

- When 60 to 240 consecutive BTC-USD minutes are available at a quarter hour,
  a separately trained CatBoost and LightGBM pair can issue an experimental
  direction in the opening minute. It uses a 60-minute feature window for
  the same 15-minute horizon. A second check allows late primary data to
  arrive. Once either model issues a direction the window is locked.
- The primary has priority at 241 or more minutes. Below 60 neither issues
  a direction. The fallback shares the freshness limit, exact settlement
  time and strict candle checks. It never consumes the published hybrid,
  Kalshi or order book estimates.
- Up to 30 days of examples are used. Each example needs 60 consecutive
  minutes of inputs followed by 15 complete minutes for the label. The
  displayed seven-day historical check uses a separate fit on earlier data
  with an embargo at the split. It does not establish a profitable edge.
- `recovery_calls` holds fallback records. The status API exposes them under
  `recovery` with their own live direction, recent history and running counts.
  They never enter primary pairs, primary confidence or DeepLOB training.
  The worker issues no orders.

Run the full test suite with an isolated database, including
`test_coinbase_recovery.py`, `test_rolling_direction.py`, `test_v5.py` and
`test_v5_recovery.py`.

## Prospective 50/50 comparison

The worker freezes one new score per eligible UTC quarter hour, averaging
the unrounded primary V5 score and the published Coinbase hybrid up percentage
divided by 100. Both forecasts must match the same BTC-USD opening reference
and 15-minute horizon and be available within the first minute. Recovery,
late matches and older forecasts cannot create entries. A score of 0.5 or
above means SUBE. The final price must exceed the reference for SUBE to win.

The status endpoint reports the three hit counts over exactly the same
confirmed closes in `blend`. Missing forecasts and unconfirmed closes do
not enter that denominator. This comparison runs independently of the
original first 500 pairs, persists across restarts and issues no orders.
See `tests/test_v5_blend.py` for migration, timing and scoring tests.

## Additional prospective comparisons

The primary is committed before any new inference. A separate XGBoost
classifier uses price and volume features. A logistic classifier uses signed
candle volume, volume-weighted close location and relative volume. This is
a proxy for pressure. Resting bid/ask size imbalance is displayed separately
when the 32 pre-open Coinbase snapshots pass validation. Neither classifier
uses prediction-market quotes. Both train on completed BTC-USD examples
from the latest 30 days with 241 consecutive input minutes and 15 label minutes.

The new trials average scores with equal weight. Three combines primary V5,
the original Coinbase hybrid and independent XGBoost. Four adds volume
pressure. Five adds DeepLOB only after its existing validation gate and
only with a valid current sequence. Missing components never cause a
substitution. The opening deadline remains 60 seconds. No prior windows
are filled in. These are fixed scores for direction, not probabilities
of financial return. There is no order path or automatic promotion.

GET /api/v5/status exposes trials.live, trials.latest and trials.stats.
Each variant compares with V5 on its own confirmed closes. Hybrid and
50/50 comparisons require the on-time common subset. The unmodified
500-pair study retains its own counts. See tests/test_v5_parallel.py.

## Adaptive and neural research (forward-only)

The existing engines and journals remain unchanged. Every quarter with a
valid primary V5 signal, a separate task freezes an adaptive experimental
forecast after second 20 and before second 60. It uses all available genuine
on-time Coinbase inputs. Missing inputs are omitted; disagreement and low
scores never suppress a forecast. Missing V5 inputs leave the existing
hybrid and recovery paths available.

- V5/hybrid adaptive and multi-model consensus: weights are exponentially
  related to recent Brier loss, shrunk toward equal weights. At least 40
  records in the same volatility regime enable regime-specific weights.
  Calibration uses score-bin outcomes from at least 100 prior settled calls
  and shrinks toward each raw score. Only outcomes whose recorded settlement
  check precedes the prediction boundary enter either calculation.
- TCN and LSTM: 16 consecutive 15-minute log returns derived from exact
  Coinbase closes, with local scale and volatility measures. Chronological
  80/20 validation and a one-window embargo; NumPy evaluates the exported
  small networks without loading Torch in the opening path. The seed was
  fitted with the previously audited 90-day Coinbase prices; reproduce with
  scripts/train_sequence.py and the historical score CSV. Each week a
  low-priority separate process compares both networks on a fresh chronological
  test and retains the previous parameters unless both accuracy and Brier
  improve on the same test. No test outcome is used for training.
- Flow: actual aggressor-side data (60 seconds, with trade-ID coverage) from
  the already published Coinbase hybrid payload. Separate empirical scores
  require at least 100 settled flow samples and 15 in the applicable bin.
  There is no substitution of candle volume for missing trades.
- DeepLOB continues collecting genuine L2 data. At 1,000 settled sequences
  its chronological holdout also has to beat V5 Brier, the neutral score and
  prevalence on matched windows before an independent live signal is allowed.
  Late labels and the adjacent interval are excluded from training.
- GET /api/v5/status exposes the new adaptive section, fixed component scores,
  weights, source coverage, paired V5 hit counts and Brier loss. No automatic
  promotion to the original engines or orders. Historical replay of the
  available V5/hybrid scores and neural holdout uses scripts/evaluate_adaptive.py.
  Real flow and book data have no retrospective substitutes.
