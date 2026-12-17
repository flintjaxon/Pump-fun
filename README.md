# MemeHunter Paper

A single-process Python simulation dashboard. No live-trading code, private keys,
wallet, external API key or paid dependencies. Python 3.10+; tested on 3.12.

## iPhone installation

1. Download the ZIP, save to Files, tap the ZIP to extract it. Open the folder.
2. In Safari open https://github.com/flintjaxon/Pump-fun and sign in.
   Use the desktop website (Safari page menu > Request Desktop Website) if needed.
3. On the repository's main branch choose Add file > Upload files. Tap Choose your files.
   Select the individual files from the extracted folder, NOT the ZIP or folder itself.
   The required files are app.py, dashboard.html, requirements.txt and render.yaml.
   The tests and README are optional. An existing README may be left alone.
   Commit changes to the main branch. Confirm the four files appear beside README
   at the top level of the repository.
4. Open https://dashboard.render.com/ in Safari. New > Web Service. Select Pump-fun.
   If you already created a new failed service for this repository, update its Settings
   instead of creating a third service.
5. Enter the following exact values:
   - Name: memehunter-paper (or another available name)
   - Branch: main (or the branch that contains the files)
   - Root Directory: leave EMPTY
   - Runtime / Language: Python 3
   - Build Command: pip install -r requirements.txt
   - Start Command: python app.py
   - Instance Type: Free
   - Health Check Path: /healthz (if available, otherwise set later in Settings)
6. Under Environment Variables add:
   - DASHBOARD_USERNAME: admin (or a name you choose)
   - DASHBOARD_PASSWORD: a new strong password you choose and remember
   Do not commit credentials to GitHub. The app uses Render's automatic PORT
   and RENDER variables. Do not add MARKET, SOURCE, wallet keys, or trading keys.
7. Deploy. If an existing service, choose Manual Deploy > Deploy latest commit.
   Check the Logs for "MemeHunter PAPER ONLY listening on 0.0.0.0:10000"
   (the number may vary depending on PORT). Open the service URL at the top.
8. Sign in at the browser's login prompt. Select Demo / synthetic prices, pick
   the 3%, 4%, or 5% allocation, and tap Start. Within seconds the demo should
   populate positions and trades. Tap Stop, then Reset $100 to clear demo data.
   Select Solana market feed and tap Start. Allow a minute for the next scan.
   A lack of candidates or trades can be normal; do not loosen filters blindly.
9. Export trades CSV before closing the site or redeploying.

The render.yaml is an optional Blueprint configuration; manual Web Service setup
above is sufficient. Do not create a second service using the Blueprint if you
already have one. Select Free, not a paid instance. Render free services can
sleep after inactivity, restart, or exhaust free usage; there is no reliable 24/7
monitoring or durable storage. The simulated ledger is in RAM and starts at
$100 after any restart. Stop pauses all monitoring without closing positions.

## Strategy assumptions (simulation only)

- Market mode polls GeckoTerminal new and trending Solana pools every 60 seconds.
  It filters by Pump-related DEX metadata or common mint suffix "pump", a heuristic
  rather than a verified launch history. It cannot discover every Pump.fun launch
  or every bonding-curve coin, and relies on provider indexing.
- Screens for $10k liquidity, $1k 5-minute volume, at least 10 buys and 3 sells,
  buy count greater than sell count, and positive 5-minute change up to 40%.
- Allocates 3–5% of simulated portfolio equity per new position, capped by cash
  and a maximum of 5 simultaneous positions. This is an allocation cap, not
  guaranteed realized loss or a recommendation. No leverage or re-entry in a
  token already exited until reset.
- 20% stop from simulated buy fill; +30% price target sells 80% of original
  quantity; keeps a 20% moon bag with a 25% trailing price exit. Stop/target
  are evaluated on sampled prices, not guaranteed executions. Fee 0.5% and
  slippage 1% on each side; actual costs and execution can be much worse.
- Pool identity is tracked, not just token symbol; open-pool quotes are requested
  separately. Missing prices remain last-known marks; no new entries when data
  is incomplete. On provider 429, wait at least 120 seconds before next request.
- Demo is synthetic and should not be compared with market results. Reset
  before switching between feeds. A simulated return does not establish
  profitability. No profitable-wallet tracking is included in this version.
- In-memory account shared by anyone who knows the dashboard password.
  HTTPS handled by Render. Local startup without password binds loopback only.

## Run and test locally

    python -m pip install -r requirements.txt
    python app.py

Open http://127.0.0.1:8000. To run automated tests:

    python -m unittest -v test_memehunter
    node test_dashboard.mjs

The second command uses Node 18+ only for testing JavaScript handlers,
not for deployment. It uses a lightweight DOM stub and a real Python HTTP
server, not a physical iPhone or full browser.

## Troubleshooting

- Missing requirements.txt: confirm files are on the repo root and Root Directory is blank.
- Yarn build: set Runtime to Python 3.
- 503 asking for password: add the exact DASHBOARD_PASSWORD environment variable.
- Login repeatedly prompts: verify your own username/password in Render, save,
  redeploy and use a private Safari tab.
- No trades: confirm mode and status, wait for the scan; market screens are
  intentionally restrictive. Try Demo after reset to test controls.
- Rate-limit / data error: wait for cooldown; new entries are blocked while
  feed errors or missing position quotes persist.
- No credentials, live mode or wallet integration are supported.

Docs: https://api.geckoterminal.com/docs/index.html
https://render.com/docs/free
https://docs.github.com/en/repositories/working-with-files/managing-files/adding-a-file-to-a-repository
