#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_factors.py 離線單元測試（mock / 合成資料，不連網、不耗 FinMind 額度）。

執行：python -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
spec = importlib.util.spec_from_file_location(
    "build_factors",
    os.path.join(os.path.dirname(__file__), "..", "scripts", "build_factors.py"),
)
bf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bf)


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


class FakeSession:
    """依 dataset 回傳預設回應，並記錄請求次數。"""

    def __init__(self, responses):
        self.responses = responses  # dataset -> FakeResponse 或 list
        self.calls = []

    def get(self, url, params=None, timeout=None):
        dataset = (params or {}).get("dataset")
        self.calls.append(dataset)
        resp = self.responses[dataset]
        if isinstance(resp, list):
            return resp.pop(0)
        return resp


class GuardrailTest(unittest.TestCase):
    def test_zero_rows_always_rejected(self):
        with self.assertRaises(bf.DataGuardrailError):
            bf.validate_row_count(0, 159)
        with self.assertRaises(bf.DataGuardrailError):
            bf.validate_row_count(0, 0)

    def test_far_below_existing_rejected(self):
        with self.assertRaises(bf.DataGuardrailError):
            bf.validate_row_count(79, 159)  # <50%

    def test_half_or_more_allowed(self):
        bf.validate_row_count(80, 159)
        bf.validate_row_count(200, 159)

    def test_small_existing_not_blocking(self):
        # 既有 <50 列（首次產出或舊檔已被洗成小量）不擋正常產出
        bf.validate_row_count(10, 0)
        bf.validate_row_count(10, 49)

    def test_write_payload_preserves_existing_on_reject(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "factors_latest.json")
            good = {"row_count": 159, "rows": [{"stock_id": "2330"}] * 159}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(good, f)
            with self.assertRaises(bf.DataGuardrailError):
                bf.write_payload({"row_count": 0, "rows": []}, path)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["row_count"], 159)
            self.assertFalse(os.path.exists(path + ".tmp"))

    def test_write_payload_writes_when_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "factors_latest.json")
            bf.write_payload({"row_count": 2, "rows": [{}, {}]}, path)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["row_count"], 2)


class QuotaAbortTest(unittest.TestCase):
    def test_status_402_raises_immediately(self):
        session = FakeSession({
            "TaiwanStockPrice": FakeResponse(
                200, {"status": 402, "msg": "Requests reach the upper limit.", "data": []}),
        })
        fm = bf.FinMind("token", session, delay_sec=0)
        with self.assertRaises(bf.FinMindQuotaError):
            fm.get("TaiwanStockPrice", data_id="2330")
        self.assertEqual(session.calls, ["TaiwanStockPrice"])  # 不重試

    def test_http_402_raises(self):
        session = FakeSession({
            "TaiwanStockPrice": FakeResponse(402, {}),
        })
        fm = bf.FinMind("token", session, delay_sec=0)
        with self.assertRaises(bf.FinMindQuotaError):
            fm.get("TaiwanStockPrice", data_id="2330")


class DatasetUnavailableDegradeTest(unittest.TestCase):
    def test_market_value_level_error_disables_dataset(self):
        session = FakeSession({
            "TaiwanStockMarketValue": FakeResponse(
                200,
                {"status": 400,
                 "msg": "Your level is register. Please update your user level.",
                 "data": []}),
        })
        fm = bf.FinMind("token", session, delay_sec=0)
        self.assertEqual(fm.get("TaiwanStockMarketValue", data_id="2330"), [])
        # 第二檔起不再發請求，直接降級，省額度
        self.assertEqual(fm.get("TaiwanStockMarketValue", data_id="2317"), [])
        self.assertEqual(session.calls, ["TaiwanStockMarketValue"])
        self.assertIn("TaiwanStockMarketValue", fm.disabled_datasets)

    def test_resolve_market_value_proxy_when_unavailable(self):
        value, available = bf.resolve_market_value([], last_close=100.0, trade_value=1_000_000)
        self.assertFalse(available)
        self.assertEqual(value, 100.0 * 1_000_000)

    def test_resolve_market_value_uses_real_value_when_present(self):
        rows = [{"date": "2026-12-23", "market_value": 123456789}]
        value, available = bf.resolve_market_value(rows, last_close=100.0, trade_value=1)
        self.assertTrue(available)
        self.assertEqual(value, 123456789.0)


if __name__ == "__main__":
    unittest.main()
