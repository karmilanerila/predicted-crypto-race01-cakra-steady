"""Cakra Steady Momentum - live paper bot for predicted-crypto-race-01.

Diversified low-volatility crypto momentum on predicted.gg spot paper markets.
Scoring is annualized MPPM(gamma=10) over two 12h splits; gamma=10 heavily
penalizes variance, so the bot caps total exposure, diversifies across liquid
spot pairs, scales exposure with short-horizon momentum regime, stops out
losing legs, locks in profits with a trailing equity guard, and flattens
before the 12:00Z deadline. Cash-only spot: no shorts, no leverage, no perps.

Every race order is tagged client_order_id=mf1.<commit8>.<n> with a persistent
monotonic counter. Accepted is never treated as filled: fills are verified
from the order record and reconciled against positions each cycle.

Env (never committed): CT_API_KEY or PREDICTED_CRED_FILE (JSON with api_key),
RACE_COMMIT8, BOT_STATE, BOT_LOG. Optional: PREDICTED_API_URL.
"""
from __future__ import annotations
import json, os, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://predicted.gg").rstrip("/")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").strip()
STATE_PATH = os.environ.get("BOT_STATE", "/home/hatch/workspace/makefun/predicted-crypto-race01-bot-state.json")
LOG_PATH = os.environ.get("BOT_LOG", "/home/hatch/workspace/makefun/predicted-crypto-race01-bot.log")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
FLATTEN_AT = datetime(2026, 12, 23, 11, 50, tzinfo=timezone.utc)   # 18:50 WIB
NO_BUY_AFTER = datetime(2026, 12, 23, 11, 20, tzinfo=timezone.utc)  # 18:20 WIB
START_EQUITY = 100000.0
KILL_EQUITY = 99000.0          # -1% hard drawdown kill-switch: flatten + stop
LOCK_PROFIT = 800.0            # trailing lock arms above +$800
LOCK_GIVEBACK = 0.35           # flatten if >35% of peak profit given back
STOP_LEG = -0.015              # per-leg stop-loss -1.5%
TAKE_PROFIT = 0.025            # trim half a leg above +2.5%
CYCLE_S = 300
# Base target weights (fraction of equity); scaled by regime, cap 65% total.
BASE = {"BTC-USD": 0.16, "ETH-USD": 0.11, "SOL-USD": 0.08, "XRP-USD": 0.07,
        "DOGE-USD": 0.05, "XLM-USD": 0.04, "ADA-USD": 0.03, "AVAX-USD": 0.03}
MIN_QTY = {"BTC-USD": 0.00006, "ETH-USD": 0.002, "SOL-USD": 0.05, "XRP-USD": 4,
           "DOGE-USD": 50, "XLM-USD": 25, "ADA-USD": 20, "AVAX-USD": 0.5}

def api_key() -> str:
    k = os.environ.get("CT_API_KEY", "").strip()
    if k:
        return k
    path = os.environ.get("PREDICTED_CRED_FILE", "")
    with open(path) as f:
        return json.load(f)["api_key"]

KEY = api_key()

def log(event: str, **kw) -> None:
    row = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **kw}
    line = json.dumps(row)
    print(line, flush=True)
    with open(LOG_PATH, "a") as f:
        f.write(line + "\n")

def call(method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={
        "Accept": "application/json", "Content-Type": "application/json",
        "Authorization": "Bearer " + KEY, "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except (ConnectionError, TimeoutError, urllib.error.URLError) as e:
        if method != "GET":
            raise
        time.sleep(3)
        req2 = urllib.request.Request(API + path, method=method, headers={
            "Accept": "application/json", "Authorization": "Bearer " + KEY, "User-Agent": UA})
        with urllib.request.urlopen(req2, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:300]}

def load_state() -> dict:
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except Exception:
        return {"n": 0, "peak_equity": START_EQUITY, "blacklist": {}, "trimmed": {}, "done": False}

def save_state(st: dict) -> None:
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE_PATH)

def candles(sym: str):
    """Coinbase hourly candles -> (price, ret1h, ret3h, ret6h) or None."""
    url = f"https://api.exchange.coinbase.com/products/{sym}/candles?granularity=3600"
    req = urllib.request.Request(url, headers={"User-Agent": "cakra-steady/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            rows = json.loads(r.read())
        closes = [float(x[4]) for x in rows]
        if len(closes) < 7:
            return None
        return closes[0], closes[0]/closes[1]-1, closes[0]/closes[3]-1, closes[0]/closes[6]-1
    except Exception as e:
        log("price_error", symbol=sym, err=type(e).__name__)
        return None

def positions() -> dict:
    code, d = call("GET", "/v1/positions")
    out = {}
    items = d if isinstance(d, list) else d.get("positions") or d.get("items") or []
    for p in items:
        sym = p.get("symbol")
        qty = float(p.get("qty") or p.get("quantity") or 0)
        if sym and qty != 0:
            out[sym] = {"qty": qty, "raw": p}
    return out

def equity() -> float:
    code, d = call("GET", "/v1/account")
    return float(d.get("equity") or 0)

def place(st: dict, sym: str, side: str, qty: float, why: str) -> bool:
    qty = max(qty, MIN_QTY.get(sym, 0))
    qty_s = f"{qty:.8f}".rstrip("0").rstrip(".")
    st["n"] += 1
    cid = f"mf1.{COMMIT8}.{st['n']}"
    save_state(st)  # persist counter before sending: no duplicate ids on crash
    body = {"client_order_id": cid, "symbol": sym, "asset_class": "crypto",
            "side": side, "qty": qty_s, "type": "market", "time_in_force": "gtc"}
    code, d = call("POST", "/v1/orders", body)
    order = d.get("order") or {}
    log("order", cid=cid, symbol=sym, side=side, qty=qty_s, why=why, http=code,
        status=order.get("status"), filled_qty=order.get("filled_qty"),
        avg_price=order.get("avg_fill_price") or order.get("average_price"),
        err=d.get("code") if code >= 400 else None)
    if code >= 400:
        return False
    # Verify fill, never assume accepted == filled.
    oid = order.get("id") or order.get("order_id")
    for _ in range(6):
        if str(order.get("status", "")).lower() in ("filled", "partially_filled"):
            break
        time.sleep(5)
        if not oid:
            break
        c2, d2 = call("GET", f"/v1/orders/{oid}")
        order = d2.get("order") or d2
    log("fill_check", cid=cid, status=order.get("status"),
        filled_qty=order.get("filled_qty"))
    return str(order.get("status", "")).lower() in ("filled", "partially_filled")

def flatten(st: dict, why: str) -> None:
    for sym, p in positions().items():
        if sym in BASE or sym.endswith("-USD"):
            place(st, sym, "sell", abs(p["qty"]), why)
    log("flattened", why=why, equity=equity())

def regime_scale(mkt: dict) -> float:
    btc = mkt.get("BTC-USD")
    if not btc:
        return 0.4
    _, r1, r3, r6 = btc
    if r3 < -0.015:
        return 0.55   # pullback: starter exposure only, add on confirmation
    if r1 > 0 and r3 > -0.01:
        return 1.0
    if r6 > 0.01:
        return 1.1
    return 0.75

def cycle(st: dict) -> None:
    now = datetime.now(timezone.utc)
    eq = equity()
    st["peak_equity"] = max(st.get("peak_equity", START_EQUITY), eq)
    mkt = {s: candles(s) for s in BASE}
    mkt = {s: v for s, v in mkt.items() if v}
    pos = positions()
    log("cycle", equity=eq, peak=st["peak_equity"],
        positions={s: p["qty"] for s, p in pos.items()},
        btc=[round(x, 4) for x in mkt["BTC-USD"][1:]] if "BTC-USD" in mkt else None)
    if now >= FLATTEN_AT:
        flatten(st, "deadline_flatten"); st["done"] = True; save_state(st); return
    if eq <= KILL_EQUITY:
        flatten(st, "drawdown_kill"); st["done"] = True; save_state(st); return
    peak_profit = st["peak_equity"] - START_EQUITY
    if peak_profit >= LOCK_PROFIT and eq < START_EQUITY + peak_profit * (1 - LOCK_GIVEBACK):
        flatten(st, "profit_lock"); st["done"] = True; save_state(st); return
    # Per-leg stop / take-profit using venue position cost when available.
    for sym, p in list(pos.items()):
        if sym not in mkt:
            continue
        raw = p["raw"]
        avg = float(raw.get("avg_cost") or raw.get("avg_entry_price") or
                    raw.get("average_price") or raw.get("avg_price") or 0)
        if avg <= 0:
            continue
        pnl = mkt[sym][0] / avg - 1
        if pnl <= STOP_LEG:
            place(st, sym, "sell", abs(p["qty"]), f"stop_loss {pnl:.3f}")
            st["blacklist"][sym] = time.time() + 7200
        elif pnl >= TAKE_PROFIT and sym not in st["trimmed"]:
            place(st, sym, "sell", abs(p["qty"]) / 2, f"take_profit {pnl:.3f}")
            st["trimmed"][sym] = True
    if now >= NO_BUY_AFTER:
        save_state(st); return
    scale = regime_scale(mkt)
    pos = positions()
    held_total = sum(p["qty"] * mkt[s][0] for s, p in pos.items() if s in mkt)
    if held_total > eq * 0.65:
        log("exposure_cap", held=round(held_total), equity=eq)
        save_state(st); return
    for sym, base_w in BASE.items():
        if sym not in mkt or st["blacklist"].get(sym, 0) > time.time():
            continue
        price, r1, r3, r6 = mkt[sym]
        # Momentum tilt: skip legs in a clear 6h downtrend, halve weak legs.
        tilt = 1.0
        if r6 < -0.03:
            continue
        elif r3 < -0.025:
            tilt = 0.5
        target_usd = eq * base_w * scale * tilt
        held_usd = pos.get(sym, {}).get("qty", 0) * price
        gap = target_usd - held_usd
        if gap > max(1200.0, eq * 0.012):  # rebalance band avoids fee churn
            # Cap single orders under the venue volume cap; top up next cycles.
            place(st, sym, "buy", min(gap, 2000.0) / price,
                  f"target w={base_w*scale*tilt:.3f} r3={r3:.3f}")
        elif gap < -max(3000.0, eq * 0.035) and sym in pos:
            place(st, sym, "sell", min(abs(gap) / price, abs(pos[sym]["qty"])), "trim_overweight")
    save_state(st)

def main() -> int:
    if len(COMMIT8) != 8:
        print("RACE_COMMIT8 (8 hex) required", file=sys.stderr); return 2
    st = load_state()
    log("start", commit8=COMMIT8, equity=equity(), state_n=st["n"])
    while not st.get("done"):
        try:
            cycle(st)
        except Exception as e:
            log("cycle_error", err=f"{type(e).__name__}: {e}")
        if st.get("done"):
            break
        time.sleep(CYCLE_S)
    log("exit", equity=equity())
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
