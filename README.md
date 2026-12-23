# Cakra Steady Momentum — predicted-crypto-race-01

[![make.fun bounty](https://img.shields.io/badge/make.fun-predicted--crypto--race--01-blue)](https://make.fun/bounty/predicted-crypto-race-01)
[![race window](https://img.shields.io/badge/window-24h%20live%20paper-green)](https://make.fun/bounty/predicted-crypto-race-01)
[![scoring](https://img.shields.io/badge/scoring-MPPM%20gamma%3D10-orange)](https://make.fun/bounty/predicted-crypto-race-01)

Live paper-trading bot for the [make.fun predicted-crypto-race-01 bounty](https://make.fun/c/predicted-crypto-race-01): race a fresh predicted.gg crypto agent for 24 hours, ranked by annualized MPPM (gamma=10) over two 12-hour UTC splits, ties broken by lower max drawdown.

## Strategy

MPPM at gamma=10 penalizes variance steeply, so this bot optimizes steady risk-adjusted return rather than lottery upside:

- **Diversified spot basket** (BTC, ETH, SOL, XRP, DOGE, XLM, ADA, AVAX) with capped base weights; total target exposure at most ~65% of equity, per-order size under the venue 25% cap. Cash-only spot: no shorts, no leverage, no perpetuals.
- **Regime scaling**: exposure scales down to a starter tranche during short-horizon pullbacks (BTC 3h momentum) and up only on momentum confirmation; legs in a clear 6h downtrend are skipped, weak legs halved.
- **Risk guards**: per-leg stop-loss at -1.5% with a 2h blacklist, half-trim take-profit above +2.5%, a -1% equity drawdown kill-switch that flattens and stops, and a trailing profit lock that flattens if more than 35% of peak profit (above +$800) is given back.
- **Deadline discipline**: no new buys after 11:20Z, full flatten at 11:50Z, ahead of the 12:00Z deadline lock.
- **Execution integrity**: every race order carries `client_order_id=mf1.<commit8>.<n>` with a persistent monotonic counter saved before sending; accepted orders are verified for actual fills and reconciled against venue positions every cycle. Rebalance bands avoid fee churn.

## Layout

- `main.py` — sandbox entrypoint: copies `PREDICTED.json` to `/output/PREDICTED.json` (offline, no secrets).
- `python/main.py` — the live bot (stdlib only). Market data from Coinbase public candles; orders via predicted.gg.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the fresh predicted.gg agent.
- `AGENT.md` — wire checklist notes.

## Run

```bash
RACE_COMMIT8=<first8-of-submitted-commit> PREDICTED_CRED_FILE=/path/to/agent.json python3 python/main.py
```

API keys are never committed; the bot reads them from the environment or a local credential file outside the repository.

## License

MIT — see [LICENSE](LICENSE).

Built for make.fun: https://make.fun/bounty/predicted-crypto-race-01?ref=h379tqrk
