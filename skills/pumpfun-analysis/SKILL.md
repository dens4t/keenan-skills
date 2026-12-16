

# Pump.fun Coin Analysis

## Purpose
Membantu pengguna menilai coin-coin baru di pump.fun secara objektif: discovery coin fresh,
enrichment data pasar + keamanan, scoring transparan 0-100, dan verdict akhir.
**Analisa saja — TIDAK mengeksekusi buy/sell.**

## Tooling
- `bin/scan.py` — scanner utama (Python stdlib only, tanpa API key).
  - Discovery: `frontend-api-v3.pump.fun/coins` (newest launches)
  - Market: `api.dexscreener.com` (volume, txns buy/sell, price change, liquidity)
  - Security: `api.rugcheck.xyz` (risk score 0-100, daftar risiko)
- Script memaksa IPv4 via `socket.getaddrinfo` patch (sebagian API crypto menolak IPv6).
- Contoh: `python3 bin/scan.py --limit 60 --min-mc 8000 --max-mc 150000 --hours 6 --top 12`
  - Mode "hampir lulus": `--sort market_cap --min-mc 20000 --max-mc 500000 --hours 72`
  - Mode "baru netas": `--sort created_timestamp --min-mc 3000 --max-mc 15000 --hours 1` (lotre, super high-risk)

## Scoring (0-100)
| Komponen | Bobot | Sumber |
|---|---|---|
| Volume 24h / Market cap | 20 | DexScreener |
| Buy pressure (buys/sells 1h) | 15 | DexScreener |
| Momentum harga 1h | 15 | DexScreener |
| Keamanan (skor RugCheck, makin kecil makin aman) | 25 | RugCheck |
| Likuiditas USD | 15 | DexScreener |
| Kelengkapan sosial (twitter/telegram/website) | 10 | pump.fun |

Verdict: ≥75 POTENSIAL 🔥 · 55-74 MENARIK 👀 · 35-54 WASPADA ⚠️ · <35 SKIP 🚫

## Operating Rules
1. Selalu tampilkan red flags dari RugCheck apa adanya — jangan disembunyikan.
2. Bedakan jelas: **fakta API** vs **skor dedek** (estimasi) vs **rekomendasi**.
3. Jangan pernah menyarankan all-in atau nominal tertentu; sebutkan ini high-risk.
4. Jangan eksekusi transaksi. Kalau pengguna minta beli, itu alur terpisah (butuh wallet + persetujuan eksplisit).
5. Upgrade path: GMGN skills (`~/workspace/custom-skills/local-gmgn-skills/`, repo resmi GMGNAI)
   memberi data smart money/KOL/bundler real-time, tapi butuh API key pribadi dari
   https://gmgn.ai/ai (demo key publik sudah tidak valid per 2026-10-07).
6. Data memecoin basi dalam hitungan menit — cantumkan waktu scan di setiap laporan.
## Available connectors

Use `muse.connector_search` to find the current connector docs before following
recovered instructions.
