"""Python 核心层单元测试（不依赖网络与浏览器）。"""
import os
import tempfile
import unittest

from src import build, features, research, store


class CoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = store.load_rules()
        con = store.connect()
        cls.bars = store.load_bars(con, adj="qfq")
        cls.idx_bars = store.load_bars(con, adj="idx", code="399006")

    def test_validate_rejects_bad_rows(self):
        self.assertFalse(store.validate([])["ok"])
        bad = [
            {"date": "2026-01-02", "open": 10, "high": 9, "low": 8, "close": 9.5, "volume": 100, "amount": 1000, "turnover": 1},
            {"date": "2026-01-02", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 100, "amount": 1000, "turnover": 1},
        ]
        res = store.validate(bad)
        self.assertFalse(res["ok"])
        self.assertTrue(any("重复日期" in e for e in res["errors"]))
        self.assertTrue(any("OHLC" in e for e in res["errors"]))

    def test_features_parity_shape(self):
        feat = features.compute(self.bars, self.rules)
        self.assertEqual(len(feat), len(self.bars))
        self.assertEqual(feat[0]["state"], "数据不足")
        self.assertIn(feat[-1]["state"], self.rules["state"]["states"])
        self.assertIsNotNone(feat[-1]["atr14"])
        self.assertIsNotNone(feat[-1]["rsi14"])
        self.assertGreater(features.trailing_stop_pct(feat[-1], self.rules), 0)

    def test_regime_forward(self):
        feat = features.compute(self.bars, self.rules)
        idx_map = {b["date"]: b["close"] for b in self.idx_bars}
        aligned = [idx_map.get(b["date"]) for b in self.bars]
        rg = research.regime_forward(feat, aligned, self.rules)
        if self.idx_bars:
            self.assertGreater(rg["n"], 0)
            self.assertLessEqual(rg["mdd10_mean"], 0)
        empty = research.regime_forward(feat, [None] * len(feat), self.rules)
        self.assertEqual(empty["n"], 0)

    def test_public_position_zeroed(self):
        pos = store.load_json(os.path.join(store.CONFIG_DIR, "position.published.json"))
        pub = build._public_position(pos)
        self.assertEqual(pub["cash"], 0)
        for lot in pub["lots"]:
            self.assertEqual(lot["shares"], 0)
            self.assertEqual(lot["cost"], 0)


if __name__ == "__main__":
    unittest.main()
