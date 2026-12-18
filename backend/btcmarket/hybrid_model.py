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
import httpx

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
def kalshi_features(candle):
    try:
        bid = float(candle["yes_bid"]["close_dollars"])
        ask = float(candle["yes_ask"]["close_dollars"])
        price = float(candle["price"]["close_dollars"])
        volume = float(candle["volume_fp"])
        interest = float(candle["open_interest_fp"])

        if not 0 <= bid <= ask <= 1:
            return None

        values = {
            "midpoint": (bid + ask) / 2,
            "spread": ask - bid,
            "price": price,
            "volume": np.log1p(volume),
            "open_interest": np.log1p(interest)
        }

        if not all(np.isfinite(v) for v in values.values()):
            return None

        return values

    except (KeyError, TypeError, ValueError):
        return None
import asyncio
from datetime import datetime

async def build_kalshi_dataset(limit=200):
    markets = await fetch_kalshi_history(limit)
    records = []

    for market in markets:
        if market.get("result") not in ("yes", "no"):
            continue

        start = int(datetime.fromisoformat(
            market["open_time"].replace("Z", "+00:00")
        ).timestamp())

        end = int(datetime.fromisoformat(
            market["close_time"].replace("Z", "+00:00")
        ).timestamp())

        if end - start != 900:
            continue

        try:
            candles = await fetch_kalshi_candles(
                market["ticker"], start, start + 60
            )
        except httpx.HTTPError:
            await asyncio.sleep(2)
            continue

        for candle in candles:
            if candle.get("end_period_ts") != start + 60:
                continue

            features = kalshi_features(candle)

            if features is not None:
                records.append({
                    **features,
                    "timestamp": start,
                    "ticker": market["ticker"],
                    "target": int(market["result"] == "yes")
                })
                break

        await asyncio.sleep(0.2)

    return pd.DataFrame(records)


def train_kalshi_model(dataset):
    if len(dataset) < 100:
        raise ValueError("Insufficient Kalshi data")

    dataset = dataset.drop_duplicates("ticker")
    dataset = dataset.sort_values("timestamp")

    X = dataset.drop(columns=[
        "timestamp", "ticker", "target"
    ])
    y = dataset["target"].astype(int)

    a = int(len(X) * 0.70)
    b = int(len(X) * 0.85)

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
        model.fit(X.iloc[:a], y.iloc[:a])

        p = model.predict_proba(X.iloc[a:b])

        losses.append(log_loss(
            y.iloc[a:b], p, labels=[0, 1]
        ))

    weights = 1 / np.maximum(losses, 0.001)
    weights /= weights.sum()

    p = sum(
        w * m.predict_proba(X.iloc[b:])[:, 1]
        for w, m in zip(weights, models)
    )

    report = {
        "source": "kalshi",
        "accuracy": float(accuracy_score(
            y.iloc[b:], p >= 0.5
        )),
        "brier_score": float(brier_score_loss(
            y.iloc[b:], p
        )),
        "samples": len(p),
        "weights": weights.tolist(),
        "market_baseline_brier": float(
            brier_score_loss(
                y.iloc[b:], X.iloc[b:]["midpoint"]
            )
        )
    }

    return models, weights, report
