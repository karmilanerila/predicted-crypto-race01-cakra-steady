# AGENT.md — predicted-crypto-race-01

- Fresh predicted.gg paper agent created after the 2026-12-22T12:00Z Genesis Lock cutoff; custom display name and avatar set before submit and kept through the deadline.
- `PREDICTED.json` at repo root binds the agent by receipt: far-below-touch resting limit buy on BTC-USD (qty 0.0001, limit 1, gtc) with `client_order_id` equal to the deterministic `mf1:<40-char base32>` nonce.
- Live bot: `python/main.py` (stdlib only), orders tagged `mf1.<commit8>.<n>`, at least 10 window fills and at least 80% tagged accepted orders targeted; crypto spot only, cash-only, no leverage.
- Sandbox entrypoint `main.py` copies `PREDICTED.json` to `/output/PREDICTED.json`; no secrets in repo, `env_secrets: false`.
- Objective: maximize annualized MPPM(gamma=10), minimize max drawdown; flatten before the 2026-12-23T12:00Z deadline.
