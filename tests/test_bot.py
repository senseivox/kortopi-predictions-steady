import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)


def make_bot(transport=None):
    tmp = tempfile.mkdtemp()
    state = bot.State(os.path.join(tmp, "state.json"))
    return bot.Bot(transport or bot.MockTransport(), "abcd1234", state)


class TestFilters(unittest.TestCase):
    def test_favorite_side(self):
        self.assertEqual(bot.favorite_side(0.85), (0, 0.85))
        idx, price = bot.favorite_side(0.15)
        self.assertEqual(idx, 1)
        self.assertAlmostEqual(price, 0.85)
        self.assertIsNone(bot.favorite_side(0.50))   # koin flip: varians maks
        self.assertIsNone(bot.favorite_side(0.99))   # ekstrem: carry tak sebanding
        self.assertIsNone(bot.favorite_side(0.01))   # longshot

    def test_market_ok_rejects_near_resolution(self):
        market = {"price": "0.85", "bid": "0.84", "ask": "0.86",
                  "liquidity": "100000", "ends_at": "2027-01-01T00:00:00Z"}
        self.assertIsNone(bot.market_ok(market, NOW))
        market["ends_at"] = "2027-02-01T00:00:00Z"
        self.assertIsNotNone(bot.market_ok(market, NOW))

    def test_market_ok_rejects_wide_spread_and_thin(self):
        base = {"price": "0.85", "bid": "0.80", "ask": "0.90",
                "liquidity": "100000", "ends_at": "2027-02-01T00:00:00Z"}
        self.assertIsNone(bot.market_ok(base, NOW))
        base.update(bid="0.84", ask="0.86", liquidity="100")
        self.assertIsNone(bot.market_ok(base, NOW))

    def test_rounding(self):
        self.assertEqual(bot.round_down_step(123.456, "0.01"), 123.45)
        self.assertAlmostEqual(bot.round_price(0.854, "0.01"), 0.85)


class TestTick(unittest.TestCase):
    def test_entry_orders_tagged_and_capped(self):
        b = make_bot()
        hb = b.tick(NOW)
        self.assertEqual(len(hb["orders"]), 6)
        for o in hb["orders"]:
            self.assertRegex(o["client_order_id"], r"^mf1\.abcd1234\.\d+$")
        notionals = [float(o["notional"]) for o in b.t.orders]
        self.assertTrue(all(n <= 0.24 * 100000 for n in notionals))
        self.assertLessEqual(sum(notionals), 0.48 * 100000 + 1)

    def test_counter_unique_across_ticks(self):
        b = make_bot()
        b.tick(NOW)
        b.tick(datetime(2026, 12, 30, 13, 0, tzinfo=timezone.utc))
        ids = [o["client_order_id"] for o in b.t.orders]
        self.assertEqual(len(ids), len(set(ids)))

    def test_flatten_before_deadline(self):
        t = bot.MockTransport()
        t.positions = {"MOCK0_YES.POLYMARKET": 100.0}
        b = make_bot(t)
        hb = b.tick(datetime(2027, 1, 2, 23, 0, tzinfo=timezone.utc))
        self.assertEqual(hb["note"], "flatten")
        self.assertEqual(hb["orders"][0]["side"], "sell")

    def test_volume_cap_blocks_buy(self):
        class CapTransport(bot.MockTransport):
            def request(self, method, path, body=None):
                if method == "POST":
                    return 422, {"code": "volume_cap"}
                return super().request(method, path, body)
        b = make_bot(CapTransport())
        b.tick(NOW)
        self.assertTrue(b.state.data["blocked_buy"])


if __name__ == "__main__":
    unittest.main()
