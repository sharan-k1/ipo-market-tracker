# IPO & Market Tracker

A mobile-friendly web app (installable as a PWA) with three tabs:

- **IPOs**: open and upcoming IPOs with GMP-based estimated profit per lot, filters and sorting. The **Listed (30 days)** filter shows IPOs that listed in the last 30 days with the GMP shown before listing, and the actual listing gain where InvestorGain provides it.
- **Market**: NIFTY 50, SENSEX, NIFTY BANK, NIFTY IT, India VIX, USD/INR and S&P 500 with one-month trend lines; market breadth; top gainers and losers; "stocks to watch" (moves of 3% or more, stocks near 52-week highs or lows); and which stocks are in the news.
- **News**: market, stock and IPO headlines from Economic Times, Moneycontrol, Mint and Google News, each tagged with the companies it mentions and their move today.

## How it works

```
GitHub Actions (every 15 min in market hours, every 2 h otherwise)
  └─ scripts/fetch_data.py ──► data/ipos.json, data/market.json, data/news.json
                                 └─ committed to the repo and deployed to GitHub Pages
index.html (the app) ──► reads data/*.json from the same site
```

Fetching on the server side means the browser never calls third-party sites directly, so the CORS blocks that can stop the page from loading data don't apply.

Sources: InvestorGain (IPO GMP), Yahoo Finance chart API (prices, may be delayed), and publishers' RSS feeds (headlines and links only). These are unofficial public endpoints and can change or rate-limit at any time. If one source fails, the others still update and the last good file is kept.

## Set up

1. Push this folder to a GitHub repo.
2. **Settings → Pages → Source: GitHub Actions.**
3. **Actions → Update data and deploy → Run workflow** (it also runs on every push to `main`).
4. Open `https://<your-user>.github.io/<repo>/` on your phone and choose **Add to Home Screen**.

## Customize

Edit `scripts/config.json`:

- `indices`: which indices to show (Yahoo symbols).
- `stocks`: the stocks to track for movers and alerts, plus the `keywords` used to spot them in headlines. The list is the NIFTY 50 as of 2025; update it when the index changes.
- `bigMovePct`: the daily move (%) that counts as a big move.
- `newsFeeds`: RSS feeds to pull.

## Run locally

```bash
python scripts/fetch_data.py      # needs internet access to the sources
python -m http.server 8080        # then open http://localhost:8080
```

## Disclaimer

GMP is indicative and unofficial and doesn't guarantee listing gains. Profit figures are estimates for one lot. Nothing here is investment advice.
