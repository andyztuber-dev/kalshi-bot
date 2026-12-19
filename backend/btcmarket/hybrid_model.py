import asyncio
from datetime import datetime

import httpx
import numpy as np
import pandas as pd

from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import accuracy_score, log_loss, brier_score_loss


def build_features(candles):
    df = pd.DataFrame(candles).sort_values("time")
    df = df.drop_duplicates("time")
    df = df.set_index("time")
    df = df.reindex(range(int(df.index.min()),
                          int(df.index.max()) + 60, 60))

    price = df["close"].where(df["close"] > 0)
    returns = np.log(price).diff()
    features = pd.DataFrame(index=df.index)

    for period in [1, 3, 5, 15, 30]:
        features[f"momentum_{period}"] = (
            price.pct_change(period, fill_method=None)
        )

    features["ema"] = (
        price.ewm(span=12).mean() /
        price.ewm(span=26).mean() - 1
    )

    gain = returns.clip(lower=0).rolling(14).mean()
    loss = (-returns.clip(upper=0)).rolling(14).mean()

    features["rsi"] = gain / (gain + loss + 1e-12)
    features["volatility"] = returns.rolling(15).std()

    volume = df["volume"]
    vwap = (
        (price * volume).rolling(15).sum() /
        volume.rolling(15).sum().replace(0, np.nan)
    )

    features["vwap"] = price / vwap - 1
    features["volume_ratio"] = (
        volume / volume.rolling(30).mean().replace(0, np.nan)
    )

    features["range"] = (
        (df["high"] - df["low"]) / price
    )

    valid = price.notna().rolling(60).sum() == 60
    features.loc[~valid, :] = np.nan

    future = price.shift(-15)
    target = (future > price).astype(float)
    target[future.isna() | price.isna()] = np.nan

    return features.replace([np.inf, -np.inf], np.nan), target


def train_model(candles):
    features, target = build_features(candles)

    dataset = features.assign(target=target).dropna()

    X = dataset.drop(columns="target")
    y = dataset["target"].astype(int)

    if len(X) < 1000:
        raise ValueError("Insufficient historical data")

    n = len(X)
    a = int(n * 0.70)
    b = int(n * 0.85)

    X_train, y_train = X.iloc[:a-15], y.iloc[:a-15]
    X_val, y_val = X.iloc[a:b-15], y.iloc[a:b-15]
    X_test, y_test = X.iloc[b:], y.iloc[b:]

    models = [
        XGBClassifier(
            n_estimators=200,
            max_depth=3,
            learning_rate=0.03,
            eval_metric="logloss",
            n_jobs=1,
            random_state=42
        ),
        LGBMClassifier(
            n_estimators=200,
            num_leaves=15,
            learning_rate=0.03,
            verbosity=-1,
            n_jobs=1,
            random_state=42
        ),
        make_pipeline(
            StandardScaler(),
            LogisticRegression(max_iter=2000)
        )
    ]

    losses = []

    for model in models:
        model.fit(X_train, y_train)
        probability = model.predict_proba(X_val)
        losses.append(
            log_loss(y_val, probability, labels=[0, 1])
        )

    weights = 1 / np.maximum(losses, 0.001)
    weights = weights / weights.sum()

    probability = sum(
        weight * model.predict_proba(X_test)[:, 1]
        for weight, model in zip(weights, models)
    )

    report = {
        "accuracy": float(
            accuracy_score(y_test, probability >= 0.5)
        ),
        "brier_score": float(
            brier_score_loss(y_test, probability)
        ),
        "log_loss": float(
            log_loss(y_test, probability, labels=[0, 1])
        ),
        "samples": len(X_test),
        "weights": weights.tolist()
    }

    return models, weights, report


def predict(models, weights, candles):
    features, _ = build_features(candles)
    latest = features.tail(1)

    if latest.empty or latest.isna().any().any():
        return None

    probability = sum(
        weight * model.predict_proba(latest)[0, 1]
        for weight, model in zip(weights, models)
    )

    return {
        "up": round(float(probability) * 100, 2),
        "down": round((1 - float(probability)) * 100, 2),
        "experimental": True
    }
KALSHI_API = "https://external-api.kalshi.com/trade-api/v2"

async def fetch_kalshi_history(limit=200):
    markets = []
    cursor = None

    async with httpx.AsyncClient(timeout=30) as client:
        while len(markets) < limit:
            params = {
                "series_ticker": "KXBTC15M",
                "status": "settled",
                "limit": min(200, limit - len(markets))
            }

            if cursor:
                params["cursor"] = cursor

            response = await client.get(
                f"{KALSHI_API}/markets",
                params=params
            )
            response.raise_for_status()
            data = response.json()

            markets.extend(data.get("markets", []))
            cursor = data.get("cursor")

            if not cursor or not data.get("markets"):
                break

    return markets


async def fetch_kalshi_candles(ticker, start, end):
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            f"{KALSHI_API}/series/KXBTC15M/markets/{ticker}/candlesticks",
            params={
                "start_ts": int(start),
                "end_ts": int(end),
                "period_interval": 1
            }
        )
        response.raise_for_status()

        return response.json().get("candlesticks", [])
KALSHI_FEATURES = (
    "yes_bid", "yes_ask", "no_bid", "no_ask", "midpoint", "spread",
    "price", "volume", "open_interest", "log_strike",
)


def market_window(market):
    """Only ordinary 15-minute contracts with a known strike."""
    try:
        start = int(datetime.fromisoformat(market["open_time"].replace("Z", "+00:00")).timestamp())
        end = int(datetime.fromisoformat(market["close_time"].replace("Z", "+00:00")).timestamp())
        strike = float(market["floor_strike"])
        if end - start == 900 and np.isfinite(strike) and strike > 0:
            return start, end, strike
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


def kalshi_features(candle, strike):
    """Identical first-minute features for training and inference; no closing data."""
    try:
        bid = float(candle["yes_bid"]["close_dollars"])
        ask = float(candle["yes_ask"]["close_dollars"])
        price = float(candle["price"]["close_dollars"])
        volume = float(candle["volume_fp"])
        interest = float(candle["open_interest_fp"])
        strike = float(strike)
        if not (0 <= bid <= ask <= 1 and 0 <= price <= 1
                and volume >= 0 and interest >= 0 and strike > 0):
            return None
        values = dict(zip(KALSHI_FEATURES, (
            bid, ask, 1 - ask, 1 - bid, (bid + ask) / 2, ask - bid,
            price, np.log1p(volume), np.log1p(interest), np.log(strike),
        )))
        return values if all(np.isfinite(v) for v in values.values()) else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def first_minute_features(market, candles):
    window = market_window(market)
    if window is None:
        return None
    start, _, strike = window
    for candle in candles:
        if candle.get("end_period_ts") == start + 60:
            features = kalshi_features(candle, strike)
            if features is not None:
                return features
    return None


async def build_kalshi_dataset(limit=400):
    markets = await fetch_kalshi_history(limit)
    records = []
    for market in markets:
        window = market_window(market)
        if window is None or market.get("result") not in ("yes", "no"):
            continue
        start, end, _ = window
        try:
            candles = await fetch_kalshi_candles(market["ticker"], start, start + 60)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise  # retry later, not a silently incomplete dataset
            if exc.response.status_code == 404:
                continue
            raise
        features = first_minute_features(market, candles)
        if features is not None:
            settlement_ts = market.get("settlement_ts")
            try:
                settled_at = max(end, datetime.fromisoformat(settlement_ts.replace("Z", "+00:00")).timestamp())
            except (AttributeError, ValueError):
                # Do not assume that a result was available at close.
                continue
            records.append({
                **features, "timestamp": start + 60, "close_ts": end,
                "settled_at": settled_at, "ticker": market["ticker"],
                "target": int(market["result"] == "yes"),
            })
        await asyncio.sleep(0.4)
    return pd.DataFrame(records)


async def fetch_official_result(ticker):
    """Public market metadata only. Unresolved or non-binary results stay pending."""
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(f"{KALSHI_API}/markets/{ticker}")
        if response.status_code == 404:
            response = await client.get(f"{KALSHI_API}/historical/markets/{ticker}")
        response.raise_for_status()
        market = response.json().get("market", {})
        if market.get("ticker") != ticker or market.get("status") not in ("settled", "finalized"):
            return None
        result = market.get("result")
        return result if result in ("yes", "no") else None


def chronological_partitions(dataset):
    """Purge labels not officially available at each subsequent split."""
    if dataset.empty:
        raise ValueError("Insufficient Kalshi data")
    dataset = dataset.drop_duplicates("ticker").sort_values("timestamp")
    dataset = dataset.dropna(subset=[*KALSHI_FEATURES, "target", "settled_at", "close_ts"])
    dataset = dataset[(dataset["settled_at"] >= dataset["close_ts"]) &
                      (dataset["close_ts"] > dataset["timestamp"])]
    if len(dataset) < 100:
        raise ValueError("Insufficient distinct settled Kalshi contracts")
    a = int(len(dataset) * 0.70)
    b = int(len(dataset) * 0.85)
    train = dataset.iloc[:a]
    validation = dataset.iloc[a:b]
    test = dataset.iloc[b:]
    train = train[train["settled_at"] < validation.iloc[0]["timestamp"]]
    validation = validation[validation["settled_at"] < test.iloc[0]["timestamp"]]
    if len(train) < 50 or len(validation) < 10 or len(test) < 10 or train["target"].nunique() != 2:
        raise ValueError("Insufficient chronological train/validation/test data")
    return train, validation, test


def train_kalshi_model(dataset):
    train, validation, test = chronological_partitions(dataset)
    X_train, y_train = train[list(KALSHI_FEATURES)], train["target"].astype(int)
    X_val, y_val = validation[list(KALSHI_FEATURES)], validation["target"].astype(int)
    X_test, y_test = test[list(KALSHI_FEATURES)], test["target"].astype(int)

    models = [
        XGBClassifier(
            n_estimators=100,
            max_depth=3,
            learning_rate=0.03,
            eval_metric="logloss",
            n_jobs=1,
            random_state=42
        ),
        LGBMClassifier(
            n_estimators=100,
            num_leaves=15,
            verbosity=-1,
            n_jobs=1,
            random_state=42
        ),
        make_pipeline(
            StandardScaler(),
            LogisticRegression(max_iter=2000)
        )
    ]

    losses = []

    for model in models:
        model.fit(X_train, y_train)

        p = model.predict_proba(X_val)

        losses.append(log_loss(
            y_val, p, labels=[0, 1]
        ))

    weights = 1 / np.maximum(losses, 0.001)
    weights /= weights.sum()

    p = sum(
        w * m.predict_proba(X_test)[:, 1]
        for w, m in zip(weights, models)
    )

    report = {
        "source": "kalshi",
        "accuracy": float(accuracy_score(
            y_test, p >= 0.5
        )),
        "brier_score": float(brier_score_loss(
            y_test, p
        )),
        "samples": len(p),
        "train_samples": len(train),
        "validation_samples": len(validation),
        "log_loss": float(log_loss(y_test, p, labels=[0, 1])),
        "market_baseline_accuracy": float(accuracy_score(y_test, X_test["midpoint"] >= 0.5)),
        "test_start": int(test.iloc[0]["timestamp"]),
        "test_end": int(test.iloc[-1]["timestamp"]),
        "target": "official_kalshi_yes_no",
        "weights": weights.tolist(),
        "market_baseline_brier": float(
            brier_score_loss(
                y_test, X_test["midpoint"]
            )
        )
    }

    return models, weights, report



def predict_kalshi(models, weights, features):
    X = pd.DataFrame([features], columns=list(KALSHI_FEATURES))
    if X.isna().any().any():
        return None
    p = float(sum(w * model.predict_proba(X)[0, 1] for w, model in zip(weights, models)))
    if not np.isfinite(p) or not 0 <= p <= 1:
        return None
    return {"up": round(p * 100, 2), "down": round((1 - p) * 100, 2)}
