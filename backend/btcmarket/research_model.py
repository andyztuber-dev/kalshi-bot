"""Offline model tournament and net-cost stress test; never imports trading code."""
import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
from catboost import CatBoostClassifier

from backend.btcmarket.research_dataset import collect, collect_coinbase, read_recorded_depth, attach_point_in_time, FEATURES, BTC_FEATURES, DEPTH_FEATURES, ADAPTIVE_FEATURES, MINUTES
from backend.btcmarket.fees import trade_fee

REPORT_PATH = Path(__file__).parent / "artifacts/research_report_v1.json"


def model_candidates():
    # Fixed configurations before testing; new settings require a NEW holdout.
    return {
        "XGBoost": XGBClassifier(n_estimators=150, max_depth=3, learning_rate=.03, n_jobs=1, random_state=42),
        "LightGBM": LGBMClassifier(n_estimators=150, num_leaves=15, learning_rate=.03, n_jobs=1, verbosity=-1, random_state=42),
        "CatBoost": CatBoostClassifier(iterations=150, depth=4, learning_rate=.03, verbose=False,
                                       thread_count=1, random_seed=42, allow_writing_files=False),
        "LogisticRegression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)),
    }


def split_contracts(data):
    """Shared ticker boundaries across every decision minute and feature set."""
    contracts = data[["ticker", "close_ts", "settled_at"]].drop_duplicates("ticker").sort_values("close_ts")
    if len(contracts) < 150:
        raise ValueError("At least 150 distinct settled contracts required")
    a, b = int(.70*len(contracts)), int(.85*len(contracts))
    train, val, test = contracts.iloc[:a], contracts.iloc[a:b], contracts.iloc[b:]
    # Earlier label must exist before the earliest first-minute observation of the next block.
    train = train[train["settled_at"] < val.iloc[0]["close_ts"]-840]
    val = val[val["settled_at"] < test.iloc[0]["close_ts"]-840]
    return tuple(set(x["ticker"]) for x in (train, val, test))


def metrics(y, p):
    p = np.clip(np.asarray(p, dtype=float), 1e-8, 1-1e-8)
    return {"accuracy": float(accuracy_score(y, p>=.5)),
            "brier": float(brier_score_loss(y, p)),
            "log_loss": float(log_loss(y, p, labels=[0,1])), "samples": len(y)}


def net_cost_test(rows, p, slippage=0.0):
    """One hypothetical contract per observation, at quote + stress and estimated fee.
    Not executable fills: OHLC lacks available size and actual latency.
    Does not recommend positions or use bankroll, leverage or order routing.
    """
    p = np.asarray(p)
    yes = p >= .5
    ask = np.where(yes, rows["yes_ask"], rows["no_ask"])
    cost = ask + slippage
    valid = np.isfinite(cost) & (cost > 0) & (cost < 1)
    cost = cost[valid]
    payout = (yes[valid] == rows["target"].to_numpy()[valid].astype(bool)).astype(float)
    fees = np.asarray([trade_fee(1, float(x)) for x in cost])
    net = payout - cost - fees
    spent = float((cost+fees).sum())
    return {"hypothetical_contracts": int(len(net)), "excluded": int((~valid).sum()),
            "cost_with_fees": spent, "net_pnl": float(net.sum()),
            "net_roi": float(net.sum()/spent) if spent else None,
            "fee_total": float(fees.sum()), "slippage_dollars": slippage,
            "assumption": "one hypothetical contract at archived ask, no fill guarantee; estimated fees"}


def evaluate_minute(data, minute, split, features):
    sample = data[data["minute"]==minute].drop_duplicates("ticker").dropna(subset=[*features,"target"])
    train, val, test = [sample[sample.ticker.isin(t)].sort_values("timestamp") for t in split]
    if len(train)<75 or len(val)<15 or len(test)<15 or train.target.nunique()!=2:
        return {"status":"insufficient_data","train":len(train),"validation":len(val),"test":len(test)}
    Xtr, Xv, Xt = [r[list(features)] for r in (train,val,test)]
    ytr, yv, yt = [r.target.astype(int) for r in (train,val,test)]
    predictions_val = {"MarketReference": val.midpoint.to_numpy()}
    predictions_test = {"MarketReference": test.midpoint.to_numpy()}
    for name, model in model_candidates().items():
        model.fit(Xtr,ytr)
        predictions_val[name] = model.predict_proba(Xv)[:,1]
        predictions_test[name] = model.predict_proba(Xt)[:,1]
    learned = list(model_candidates())
    predictions_val["Ensemble"] = np.mean([predictions_val[k] for k in learned],axis=0)
    predictions_test["Ensemble"] = np.mean([predictions_test[k] for k in learned],axis=0)
    val_metrics = {k:metrics(yv,p) for k,p in predictions_val.items()}
    selected = min(val_metrics, key=lambda k: val_metrics[k]["brier"])
    test_metrics = {k:metrics(yt,p) for k,p in predictions_test.items()}
    for k,p in predictions_test.items():
        test_metrics[k]["simulated_at_ask"] = net_cost_test(test,p)
        test_metrics[k]["simulated_stress_2c"] = net_cost_test(test,p,.02)
    return {"status":"evaluated","minute":minute,"train":len(train),"validation":len(val),"test":len(test),
            "features":list(features),"selected_on_validation":selected,"validation_metrics":val_metrics,
            "test_metrics":test_metrics,"test_start":int(test.timestamp.min()),"test_end":int(test.timestamp.max()),
            "selected_beats_market_test":test_metrics[selected]["brier"]<test_metrics["MarketReference"]["brier"]}


def evaluate(data, requested):
    if data.empty:
        raise ValueError("No valid research rows")
    split=split_contracts(data)
    variants={"kalshi_candles":FEATURES}
    # Enriched models compare on the SAME available sample within each variant.
    if all(x in data for x in DEPTH_FEATURES):
        variants["observed_depth"] = FEATURES+DEPTH_FEATURES
    if all(x in data for x in BTC_FEATURES):
        variants["coinbase_context"] = FEATURES+BTC_FEATURES
    if all(x in data for x in (*BTC_FEATURES,*ADAPTIVE_FEATURES)):
        variants["adaptive_context"] = FEATURES+BTC_FEATURES+ADAPTIVE_FEATURES
    if all(x in data for x in (*DEPTH_FEATURES,*BTC_FEATURES)):
        variants["combined_context"] = FEATURES+DEPTH_FEATURES+BTC_FEATURES
    return {"status":"research_only","generated_at":datetime.now(timezone.utc).isoformat(),
            "requested_contracts":requested,"observed_contracts":int(data.ticker.nunique()),
            "observations":len(data),"source":"Kalshi official settled contracts",
            "experimental":True,"simulation":True,"production_model_unchanged":True,
            "depth_available":all(x in data for x in DEPTH_FEATURES),
            "coinbase_context_available":all(x in data for x in BTC_FEATURES),
            "caution":"Retrospective benchmark, including dates evaluated previously; no unseen-forward or profitability claim.",
            "variants":{name:{str(m):evaluate_minute(data,m,split,f) for m in MINUTES} for name,f in variants.items()}}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contracts",type=int,default=10000)
    parser.add_argument("--cache",default=".research-cache/kalshi_v1.jsonl")
    parser.add_argument("--db-depth",action="store_true",help="Read existing orderbook snapshots using configured database; no writes")
    parser.add_argument("--depth-csv",help="Observed ticker, timestamp (epoch seconds), book_imbalance, yes_bid_depth_log, no_bid_depth_log")
    parser.add_argument("--fetch-coinbase",action="store_true",help="Fetch public completed BTC-USD minute candles")
    parser.add_argument("--btc-cache",default=".research-cache/coinbase_v1.csv")
    parser.add_argument("--btc-csv",help="Coinbase closed_at epoch seconds, close; 1-minute completed candles")
    parser.add_argument("--report",type=Path,default=REPORT_PATH)
    args=parser.parse_args()
    if not 150<=args.contracts<=10000:
        parser.error("contracts must be between 150 and 10000")
    data=await collect(args.contracts,args.cache)
    btc = pd.read_csv(args.btc_csv) if args.btc_csv else (await collect_coinbase(data,args.btc_cache) if args.fetch_coinbase else None)
    depth=pd.read_csv(args.depth_csv) if args.depth_csv else (await asyncio.to_thread(read_recorded_depth,data) if args.db_depth else None)
    data=attach_point_in_time(data,depth,btc)
    report=evaluate(data,args.contracts)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.report.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,indent=2,allow_nan=False))
    tmp.replace(args.report)
    print(f"Evaluated {report['observed_contracts']} distinct contracts, report: {args.report}")


if __name__=="__main__":
    asyncio.run(main())
