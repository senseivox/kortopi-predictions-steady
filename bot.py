#!/usr/bin/env python3
"""Kortopi Predictions Steady — runner live predicted.gg (satu tick per panggilan).

Strategi konservatif prediction markets untuk MPPM gamma=10 pada
predicted-predictions-week-01. MPPM gamma tinggi menghukum varians jauh
lebih keras daripada return mentah (aproksimasi mu - 5*sigma^2), jadi bot
ini membeli sisi favorit (harga 0,75-0,95) dari beberapa pasar likuid yang
berakhir jauh setelah deadline: carry kecil, varians rendah, tanpa taruhan
longshot dan tanpa risiko resolusi di dalam jendela balapan.

Tidak ada kredensial di kode: API key dari env PREDICTED_API_KEY, commit8
dari env COMMIT8. Transport curl subprocess dengan timeout jelas.
DRY_RUN=1 memakai transport mock tanpa jaringan order.

Perbaikan kecil: timestamp venue tanpa zona waktu diperlakukan sebagai UTC
(sebelumnya perbandingan dengan deadline aware bisa crash), nilai non-finite
ditolak fnum, buku crossed (ask < bid) ditolak filter pasar, dan state
di-fsync sebelum os.replace agar counter anti-duplikat tahan crash.
Strategi, batas risiko, guard, dan tag logic tidak berubah.
"""
import fcntl
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

BASE = os.environ.get("PREDICTED_BASE", "https://api.predicted.gg")
STATE_DIR = os.environ.get(
    "BOT_STATE_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "state"))
DRY_RUN = os.environ.get("DRY_RUN") == "1"

# --- Batas risiko (fraksi equity) ---
GROSS_CAP = 0.48            # total notional maks 48% equity
MARKET_WEIGHT = 0.08        # target per pasar 8% equity (6 pasar)
MAX_MARKETS = 6
ORDER_CAP = 0.24            # satu order maks 24% equity (batas venue 25%)
REBALANCE_BAND = 0.015      # order hanya bila deviasi > 1,5% equity
DAILY_LOSS_BRAKE = -0.0035  # day PnL <= -0,35% -> flatten + halt hari itu
HALF_LOCK_GAIN = 0.0030     # day PnL >= +0,30% -> gross separuh, sekali/hari

# --- Filter pasar ---
FAV_MIN, FAV_MAX = 0.75, 0.95   # harga sisi favorit; hindari ekstrem >0,95
MAX_SPREAD = 0.03
MIN_LIQUIDITY = 20000.0
DEADLINE = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)
FLATTEN_FROM = DEADLINE - timedelta(hours=1)
MIN_ENDS_AFTER = DEADLINE + timedelta(hours=48)  # hindari hampir resolusi


def now_utc():
    override = os.environ.get("BOT_NOW")
    if override:
        return datetime.fromisoformat(override.replace("Z", "+00:00"))
    return datetime.now(timezone.utc)


def parse_ts(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def round_down_step(value, step):
    if not step or float(step) <= 0:
        return float(value)
    d = Decimal(str(value)) / Decimal(str(step))
    return float(d.to_integral_value(rounding=ROUND_DOWN) * Decimal(str(step)))


def round_price(value, tick):
    if not tick or float(tick) <= 0:
        return float(value)
    d = Decimal(str(value)) / Decimal(str(tick))
    return float(d.to_integral_value(rounding=ROUND_HALF_UP) * Decimal(str(tick)))


def fnum(v, default=0.0):
    try:
        out = float(v)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def favorite_side(price):
    """Harga outcome pertama -> (indeks simbol favorit, harga favorit) atau None."""
    if price is None:
        return None
    if FAV_MIN <= price <= FAV_MAX:
        return 0, price
    if 1 - FAV_MAX <= price <= 1 - FAV_MIN:
        return 1, 1 - price
    return None


def market_ok(market, now):
    """Filter satu pasar dari /v1/assets/prediction/<slug>/market."""
    price = fnum(market.get("price"), None) if market.get("price") is not None else None
    fav = favorite_side(price)
    if fav is None:
        return None
    bid, ask = fnum(market.get("bid"), None), fnum(market.get("ask"), None)
    if bid is not None and ask is not None and not (0 <= bid <= ask <= 1):
        return None  # buku crossed / di luar [0,1]: data venue tidak waras
    if bid is not None and ask is not None and ask - bid > MAX_SPREAD:
        return None
    if fnum(market.get("liquidity")) < MIN_LIQUIDITY:
        return None
    ends = parse_ts(market.get("ends_at"))
    if ends is None or ends < MIN_ENDS_AFTER:
        return None
    return fav


class CurlTransport:
    """Transport HTTP via curl, timeout jelas, key tidak pernah dilog."""

    def __init__(self, api_key, timeout=20):
        self.api_key = api_key
        self.timeout = timeout

    def request(self, method, path, body=None):
        cmd = ["curl", "-sS", "-m", str(self.timeout), "-X", method,
               "-H", "Authorization: Bearer " + self.api_key,
               "-H", "Content-Type: application/json",
               "-w", "\n%{http_code}", BASE + path]
        if body is not None:
            cmd += ["-d", json.dumps(body)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=self.timeout + 5)
        except subprocess.TimeoutExpired:
            return 0, {"code": "transport_timeout"}
        out = proc.stdout
        if "\n" not in out:
            return 0, {"code": "transport_error",
                       "message": proc.stderr.strip()[:200]}
        text, _, code = out.rpartition("\n")
        try:
            return int(code), json.loads(text) if text else {}
        except (ValueError, json.JSONDecodeError):
            return (int(code) if code.isdigit() else 0), \
                {"code": "bad_json", "message": text[:200]}


class MockTransport:
    """Transport dry-run: akun datar, pasar contoh, tanpa jaringan."""

    def __init__(self):
        self.orders = []
        self.positions = {}
        self.assets = [
            {"slug": f"mock-event-{i}", "symbols": [f"MOCK{i}_YES.POLYMARKET",
                                                    f"MOCK{i}_NO.POLYMARKET"]}
            for i in range(8)]

    def request(self, method, path, body=None):
        if path.startswith("/v1/account"):
            return 200, {"equity": "100000", "cash": "100000"}
        if path.startswith("/v1/assets?"):
            return 200, {"items": self.assets}
        if "/market" in path:
            return 200, {"price": "0.85", "bid": "0.84", "ask": "0.86",
                         "liquidity": "100000",
                         "ends_at": "2027-02-01T00:00:00Z"}
        if path.startswith("/v1/instruments/"):
            return 200, {"tradable": True, "close_only": False,
                         "min_qty": "5", "qty_increment": "0.01",
                         "price_increment": "0.01"}
        if path.startswith("/v1/positions"):
            return 200, {"items": [
                {"symbol": s, "asset_class": "prediction", "qty": str(q),
                 "mark_price": "0.85", "market_value": str(q * 0.85)}
                for s, q in self.positions.items() if q]}
        if path.startswith("/v1/orders") and method == "GET":
            return 200, {"items": self.orders}
        if path.startswith("/v1/orders") and method == "POST":
            self.orders.append(body)
            return 201, {"id": f"mock-{len(self.orders)}", "status": "filled",
                         "client_order_id": body["client_order_id"]}
        return 404, {"code": "not_found"}


class State:
    def __init__(self, path):
        self.path = path
        self.data = {"counter": 0, "sent_client_ids": [], "blocked_buy": {},
                     "half_lock_day": None, "halt_day": None,
                     "day_start": {}, "selected": []}
        if os.path.exists(path):
            with open(path) as f:
                self.data.update(json.load(f))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)


class Bot:
    def __init__(self, transport, commit8, state):
        self.t = transport
        self.commit8 = commit8
        self.state = state
        self.results = []

    def next_client_id(self):
        self.state.data["counter"] += 1
        cid = f"mf1.{self.commit8}.{self.state.data['counter']}"
        self.state.data["sent_client_ids"].append(cid)
        self.state.save()  # simpan sebelum kirim: anti duplikat saat crash
        return cid

    def place(self, symbol, side, notional=None, qty=None):
        body = {"symbol": symbol, "asset_class": "prediction", "side": side,
                "type": "market", "time_in_force": "day",
                "extended_hours": False,
                "client_order_id": self.next_client_id()}
        if qty is not None:
            body["qty"] = repr(round_down_step(abs(qty), "0.01"))
        if notional is not None:
            body["notional"] = repr(round(abs(notional), 2))
        status, resp = self.t.request("POST", "/v1/orders", body)
        self.results.append({
            "symbol": symbol, "side": side, "http": status,
            "client_order_id": body["client_order_id"],
            "notional": body.get("notional"), "qty": body.get("qty"),
            "resp_code": resp.get("code") if isinstance(resp, dict) else None,
            "resp_status": resp.get("status") if isinstance(resp, dict) else None})
        return status, resp

    def handle_error(self, symbol, side, resp, today):
        code = str((resp or {}).get("code") or
                   (resp or {}).get("message") or "").lower()
        if "session_closed" in code:
            return "session_closed"
        if "volume_cap" in code or "max_qty" in code:
            if side == "buy":
                self.state.data["blocked_buy"][symbol] = today
                self.state.save()
            return "volume_cap"
        if "below_min_qty" in code:
            return "below_min_qty"
        if "insufficient" in code or "buying_power" in code:
            return "insufficient_buying_power"
        return code or "unknown"

    def select_markets(self, now, blocked):
        """Pilih sampai MAX_MARKETS simbol favorit dari pasar terlikuid.

        Seleksi disimpan di state agar tidak churn antar tick; pasar yang
        sudah terpilih dipertahankan selama masih lolos filter.
        """
        status, resp = self.t.request(
            "GET", "/v1/assets?class=prediction&limit=60")
        if status != 200:
            return list(self.state.data.get("selected", []))
        chosen, seen_events = [], set()
        candidates = []
        for asset in resp.get("items", []):
            symbols = asset.get("symbols") or []
            if len(symbols) < 2:
                continue
            st, market = self.t.request(
                "GET", f"/v1/assets/prediction/{asset['slug']}/market")
            if st != 200:
                continue
            fav = market_ok(market, now)
            if fav is None:
                continue
            symbol = symbols[fav[0]]
            if symbol in blocked:
                continue
            # Satu posisi per event: kunci kasar dari awalan slug.
            event_key = "-".join(asset["slug"].split("-")[:4])
            candidates.append((symbol, event_key, fnum(market.get("liquidity"))))
        # Pasar lama yang masih valid didahulukan (anti churn), lalu likuiditas.
        previous = list(self.state.data.get("selected", []))
        candidates.sort(key=lambda c: (c[0] not in previous, -c[2]))
        for symbol, event_key, _liq in candidates:
            if event_key in seen_events or symbol in chosen:
                continue
            st, inst = self.t.request("GET", f"/v1/instruments/{symbol}")
            if st != 200 or not inst.get("tradable") or inst.get("close_only"):
                continue
            chosen.append(symbol)
            seen_events.add(event_key)
            if len(chosen) >= MAX_MARKETS:
                break
        if chosen:
            self.state.data["selected"] = chosen
            self.state.save()
        return chosen

    def tick(self, now=None):
        now = now or now_utc()
        today = now.date().isoformat()
        heartbeat = {"ts": now.isoformat(), "day": today, "dry_run": DRY_RUN,
                     "equity": None, "positions": {}, "day_pnl": None,
                     "orders": []}
        status, account = self.t.request("GET", "/v1/account")
        if status != 200:
            heartbeat["note"] = f"account_http_{status}"
            return heartbeat
        equity = fnum(account.get("equity") or account.get("cash"), 100000.0)
        # Day PnL dari equity awal hari UTC yang dicatat state.
        day_start = self.state.data["day_start"]
        if today not in day_start:
            day_start[today] = equity
            self.state.save()
        day_pnl = equity - fnum(day_start[today], equity)
        heartbeat.update(equity=equity, day_pnl=day_pnl)

        _, pos_resp = self.t.request("GET", "/v1/positions")
        positions, quantities = {}, {}
        for p in pos_resp.get("items", pos_resp.get("positions", [])):
            if p.get("asset_class") != "prediction":
                continue
            positions[p["symbol"]] = fnum(p.get("market_value"))
            quantities[p["symbol"]] = fnum(p.get("qty"))
            heartbeat["positions"][p["symbol"]] = {
                "qty": p.get("qty"), "market_value": p.get("market_value")}

        if day_pnl <= DAILY_LOSS_BRAKE * equity:
            self.state.data["halt_day"] = today
            self.state.save()
        flatten = now >= FLATTEN_FROM or \
            self.state.data.get("halt_day") == today
        if flatten:
            for symbol, qty in list(quantities.items()):
                if qty <= 0:
                    continue
                st, resp = self.place(symbol, "sell", qty=qty)
                if st >= 400:
                    err = self.handle_error(symbol, "sell", resp, today)
                    if err == "below_min_qty":
                        heartbeat.setdefault("dust", []).append(symbol)
                    elif err in ("session_closed", "insufficient_buying_power"):
                        break
            heartbeat["orders"] = self.results
            heartbeat["note"] = "flatten"
            return heartbeat

        scale = 1.0
        if day_pnl >= HALF_LOCK_GAIN * equity:
            if self.state.data.get("half_lock_day") != today:
                self.state.data["half_lock_day"] = today
                self.state.save()
            scale = 0.5

        blocked = {s for s, d in self.state.data["blocked_buy"].items()
                   if d == today}
        selected = self.select_markets(now, blocked)
        heartbeat["selected"] = selected
        if not selected:
            heartbeat["note"] = "no_markets_pass_filter"
            heartbeat["orders"] = self.results
            return heartbeat
        weight = min(MARKET_WEIGHT, GROSS_CAP / len(selected))

        # Kurangi posisi di luar seleksi (pasar gugur filter) secara bertahap.
        for symbol, value in list(positions.items()):
            if symbol not in selected and value > REBALANCE_BAND * equity:
                st, resp = self.place(symbol, "sell", qty=quantities[symbol])
                if st >= 400:
                    self.handle_error(symbol, "sell", resp, today)

        # Gross berjalan dihitung dari semua posisi prediction, bukan hanya
        # seleksi, agar posisi lama yang belum terjual tetap memakan cap.
        gross = sum(abs(v) for v in positions.values())
        for symbol in selected:
            target = weight * equity * scale
            current = positions.get(symbol, 0.0)
            delta = target - current
            if abs(delta) <= REBALANCE_BAND * equity:
                continue
            delta = math.copysign(min(abs(delta), ORDER_CAP * equity), delta)
            if delta > 0:
                room = GROSS_CAP * equity * scale - gross
                if room <= REBALANCE_BAND * equity:
                    continue
                delta = min(delta, room)
            if delta > 0:
                if symbol in blocked:
                    continue
                st, resp = self.place(symbol, "buy", notional=delta)
                if st < 400:
                    gross += delta
            else:
                # Jual sebagian: konversi notional ke qty via mark posisi.
                mark = current / quantities[symbol] if quantities.get(symbol) else 0
                if mark <= 0:
                    continue
                st, resp = self.place(symbol, "sell", qty=abs(delta) / mark)
            if st >= 400:
                err = self.handle_error(
                    symbol, "buy" if delta > 0 else "sell", resp, today)
                if err in ("session_closed", "insufficient_buying_power"):
                    break  # jangan spam; tick berikut verifikasi dulu
        heartbeat["orders"] = self.results
        return heartbeat


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    lock_file = open(os.path.join(STATE_DIR, "tick.lock"), "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(json.dumps({"note": "tick_already_running"}))
        return 0
    commit8 = os.environ.get("COMMIT8", "00000000")
    if DRY_RUN:
        transport = MockTransport()
    else:
        api_key = os.environ.get("PREDICTED_API_KEY", "")
        if not api_key or commit8 == "00000000":
            print(json.dumps({"error": "PREDICTED_API_KEY/COMMIT8 belum diatur"}))
            return 2
        transport = CurlTransport(api_key)
    state = State(os.path.join(STATE_DIR, "state.json"))
    heartbeat = Bot(transport, commit8, state).tick()
    hb_path = os.path.join(STATE_DIR, "heartbeat.json")
    tmp_path = hb_path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(heartbeat, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, hb_path)
    print(json.dumps(heartbeat))
    return 0


if __name__ == "__main__":
    sys.exit(main())
