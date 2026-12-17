"""MemeHunter: dependency-free, paper-only Python dashboard."""
import base64
import hmac
import json
import math
import os
import re
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError

INITIAL = 100.0
FEE = .005
SLIPPAGE = .01
STOP = .20
TARGET = .30
MOON_TRAIL = .25
MAX_POSITIONS = 5
POLL = 60
BASE = "https://api.geckoterminal.com/api/v2"
MINT = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def number(x, default=0.0):
    try:
        n = float(x)
        return n if math.isfinite(n) else default
    except (TypeError, ValueError):
        return default


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fetch(path):
    req = Request(BASE + path, headers={"Accept": "application/json;version=20230203", "User-Agent": "MemeHunter-Paper/1.0"})
    with urlopen(req, timeout=10) as response:
        return json.load(response)


def parse_pools(payload, only_pump=True):
    result = []
    for item in payload.get("data", []):
        a = item.get("attributes", {})
        r = item.get("relationships", {})
        def related(key):
            return str(r.get(key, {}).get("data", {}).get("id", ""))
        dex = related("dex")
        mint = related("base_token").removeprefix("solana_")
        pool = str(a.get("address", ""))
        if not MINT.fullmatch(mint) or not MINT.fullmatch(pool):
            continue
        # Pump-associated DEX metadata OR common pump-suffix heuristic.
        pump = "pump" in dex.lower() or mint.lower().endswith("pump")
        if only_pump and not pump:
            continue
        tx = a.get("transactions", {}).get("m5", {})
        price = number(a.get("base_token_price_usd"))
        if price <= 0:
            continue
        result.append(dict(mint=mint, pool=pool, name=str(a.get("name", mint))[:80],
            dex=dex, price=price, liquidity=number(a.get("reserve_in_usd")),
            volume=number(a.get("volume_usd", {}).get("m5")),
            buys=int(max(0, number(tx.get("buys")))), sells=int(max(0, number(tx.get("sells")))),
            change=number(a.get("price_change_percentage", {}).get("m5")),
            source="Market feed", time=timestamp()))
    return result


class Market:
    def __init__(self):
        self.next_allowed = 0.0

    def discover(self, open_pools):
        now = time.monotonic()
        if now < self.next_allowed:
            return [], "Market rate-limit cooldown; waiting for next scheduled scan."
        self.next_allowed = now + POLL
        rows = {}
        errors = []
        # Fetch open positions first, then discovery. At most three calls/minute.
        paths = []
        addresses = ",".join(p for p in open_pools if MINT.fullmatch(p))
        if addresses:
            paths.append(("/networks/solana/pools/multi/" + addresses, False))
        paths.extend((("/networks/solana/new_pools", True),
                      ("/networks/solana/trending_pools", True)))
        for path, only_pump in paths:
            try:
                for row in parse_pools(fetch(path), only_pump):
                    if only_pump or row["pool"] in open_pools:
                        rows.setdefault(row["pool"], row)
            except Exception as e:
                errors.append(type(e).__name__ + ": " + str(e)[:140])
                if isinstance(e, HTTPError) and e.code == 429:
                    delay = number(e.headers.get("Retry-After"), 120) if e.headers else 120
                    self.next_allowed = time.monotonic() + max(120, delay)
                    break
        return list(rows.values()), "; ".join(errors)


class Demo:
    def __init__(self):
        self.i = 0
    def discover(self, open_pools):
        prices = [1, 1.1, 1.42, 1.65, 1.1, .78, 1.0]
        rows = []
        for j, name in enumerate(("DEMO-ROCKET", "DEMO-COMET", "DEMO-DUST")):
            price = prices[(self.i + j) % len(prices)]
            rows.append(dict(mint="demo"+str(j), pool="demo"+str(j), name=name, dex="demo",
                price=price, liquidity=25000, volume=2500, buys=24, sells=10,
                change=5, source="Synthetic demo", time=timestamp()))
        self.i += 1
        return rows, ""


class Engine:
    def __init__(self, start_thread=True):
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.mode = "market"
        self.risk = 4
        self.generation = 0
        self.market = Market()
        self.demo = Demo()
        self.reset()
        if start_thread:
            threading.Thread(target=self.loop, daemon=True).start()

    def reset(self):
        with self.lock:
            self.generation += 1
            self.running = False
            self.cash = INITIAL
            self.positions = {}
            self.closed_mints = set()
            self.trades = []
            self.candidates = []
            self.realized = 0.0
            self.last_scan = None
            self.error = ""
            self.demo = Demo()
            self.note = "Ready. Select a feed and press Start."

    def equity(self):
        return self.cash + sum(p["qty"] * p["last"] for p in self.positions.values())

    def record(self, action, p, amount, reason, pnl=None):
        self.trades.insert(0, dict(time=timestamp(), action=action, name=p["name"],
             amount=round(amount, 4), price=p["last"], reason=reason, pnl=None if pnl is None else round(pnl, 4)))
        self.trades = self.trades[:200]

    def buy(self, r):
        amount = min(self.cash, self.equity() * self.risk / 100)
        if amount < .25:
            return
        fill = r["price"] * (1+SLIPPAGE)
        qty = amount * (1-FEE) / fill
        p = dict(name=r["name"], mint=r["mint"], pool=r["pool"], entry=fill, qty=qty,
                 original_qty=qty, cost=amount, last=r["price"], peak=r["price"],
                 moon=False, stale=False, time=r["time"])
        self.cash -= amount
        self.positions[r["pool"]] = p
        self.record("BUY", p, amount, "Activity screen")

    def sell(self, key, fraction, reason):
        p = self.positions[key]
        qty = p["qty"] * fraction
        cost = p["cost"] * fraction
        proceeds = qty * p["last"] * (1-SLIPPAGE) * (1-FEE)
        self.cash += proceeds
        pnl = proceeds - cost
        self.realized += pnl
        p["qty"] -= qty
        p["cost"] -= cost
        self.record("SELL", p, proceeds, reason, pnl)
        if fraction == 1:
            self.closed_mints.add(p["mint"])
            del self.positions[key]

    def apply(self, rows, errors=""):
        with self.lock:
            self.last_scan = timestamp()
            self.error = errors
            self.candidates = sorted(rows, key=lambda r: (r["volume"], r["buys"]), reverse=True)[:40]
            quotes = {r["pool"]:r for r in rows}
            for key in list(self.positions):
                p = self.positions[key]
                r = quotes.get(key)
                if not r or r["mint"] != p["mint"] or r["price"] <= 0:
                    p["stale"] = True
                    continue
                p["last"] = r["price"]
                p["time"] = r["time"]
                p["stale"] = False
                p["peak"] = max(p["peak"], p["last"])
                if p["moon"]:
                    if p["last"] <= p["peak"] * (1-MOON_TRAIL):
                        self.sell(key, 1, "Moon bag trailing exit")
                elif p["last"] <= p["entry"] * (1-STOP):
                    self.sell(key, 1, "Stop-loss signal")
                elif p["last"] >= p["entry"] * (1+TARGET):
                    self.sell(key, .8, "Take profit: sell 80%")
                    p["moon"] = True
                    p["peak"] = p["last"]
            # Fail closed on partial provider failure; still manage fresh open quotes.
            if not errors and not any(p["stale"] for p in self.positions.values()):
                for r in self.candidates:
                    if len(self.positions) >= MAX_POSITIONS:
                        break
                    if r["mint"] in self.closed_mints or any(p["mint"] == r["mint"] for p in self.positions.values()):
                        continue
                    if eligible(r):
                        self.buy(r)
            self.note = "Scan complete" if not errors else "Data issue — new entries paused"
            if not rows and not errors:
                self.note = "No matching pools in this feed. Waiting for next scan."

    def loop(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            with self.lock:
                if not self.running:
                    continue
                generation, mode = self.generation, self.mode
                open_pools = list(self.positions)
                provider = self.demo if mode == "demo" else self.market
            try:
                rows, error = provider.discover(open_pools)
            except Exception as e:
                rows, error = [], str(e)[:300]
            with self.lock:
                if self.running and generation == self.generation:
                    self.apply(rows, error)
            # Start/stop/reset can interrupt sleep. Provider network call has a timeout.
            self.wake.wait(5 if mode == "demo" else POLL)
            with self.lock:
                if self.running:
                    self.wake.set()

    def control(self, action, body):
        with self.lock:
            if action == "start":
                if not self.running:
                    self.running = True
                    self.note = "Scanning…"
                    self.wake.set()
            elif action == "stop":
                self.running = False
                self.generation += 1
                for p in self.positions.values():
                    p["stale"] = True
                self.note = "Stopped. Open positions are NOT monitored."
                self.wake.set()
            elif action == "reset":
                self.reset()
                self.wake.set()
            elif action == "settings":
                risk = body.get("risk", self.risk)
                mode = body.get("mode", self.mode)
                if type(risk) is not int or risk not in (3,4,5) or mode not in ("market", "demo"):
                    raise ValueError("Select a valid 3–5% allocation and feed.")
                if self.running:
                    raise ValueError("Stop first before changing settings.")
                if mode != self.mode:
                    if self.trades or self.positions:
                        raise ValueError("Reset the ledger before switching feeds.")
                    self.reset()
                    self.mode = mode
                self.risk = risk
            else:
                raise ValueError("Unknown action.")
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            return dict(running=self.running, mode=self.mode, risk=self.risk, cash=self.cash,
              equity=self.equity(), realized=self.realized, positions=[dict(p) for p in self.positions.values()],
              trades=list(self.trades), candidates=list(self.candidates), last_scan=self.last_scan,
              error=self.error, note=self.note, stale=any(p["stale"] for p in self.positions.values()))


def eligible(r):
    return (r["liquidity"] >= 10000 and r["volume"] >= 1000 and r["buys"] >= 10
            and r["sells"] >= 3 and r["buys"] > r["sells"] and 0 < r["change"] <= 40)


ENGINE = Engine()


class Handler(BaseHTTPRequestHandler):
    server_version = "MemeHunter"
    def output(self, status, value, mime="application/json"):
        data = json.dumps(value, allow_nan=False).encode() if mime == "application/json" else value
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="MemeHunter", charset="UTF-8"')
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        password = os.getenv("DASHBOARD_PASSWORD", "")
        user = os.getenv("DASHBOARD_USERNAME", "admin")
        if not password:
            if os.getenv("RENDER"):
                self.output(503, {"error": "Set DASHBOARD_PASSWORD in Render Environment, then redeploy."})
                return False
            return True  # local-only default; server binds localhost outside Render
        expected = "Basic " + base64.b64encode((user+":"+password).encode()).decode()
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
            self.output(401, {"error": "Login required"})
            return False
        return True

    def do_GET(self):
        if self.path == "/healthz":
            return self.output(200, {"ok": True, "mode": "paper-only"})
        if not self.authorized():
            return
        if self.path == "/api/state":
            self.output(200, ENGINE.snapshot())
        elif self.path == "/":
            from pathlib import Path
            self.output(200, Path(__file__).with_name("dashboard.html").read_bytes(), "text/html; charset=utf-8")
        else:
            self.output(404, {"error":"Not found"})

    def do_POST(self):
        if not self.authorized():
            return
        if not self.path.startswith("/api/") or self.headers.get("X-MemeHunter") != "paper":
            return self.output(403, {"error":"Request rejected"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 4096:
                raise ValueError("Invalid body length")
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("Expected JSON object")
            result = ENGINE.control(self.path[5:], body)
            self.output(200, result)
        except (ValueError, TypeError) as e:
            self.output(400, {"error":str(e)})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    host = "0.0.0.0" if os.getenv("RENDER") else "127.0.0.1"
    print(f"MemeHunter PAPER ONLY listening on {host}:{port}", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
