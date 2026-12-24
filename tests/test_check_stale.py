#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_stale.py 離線單元測試（合成資料，不連網、不耗 FinMind 額度）。

執行：python -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

spec = importlib.util.spec_from_file_location(
    "check_stale",
    os.path.join(os.path.dirname(__file__), "..", "scripts", "check_stale.py"),
)
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)

NOW = datetime(2026, 12, 24, 7, 0, tzinfo=timezone.utc)


def write_payload(tmpdir, payload):
    path = os.path.join(tmpdir, "factors_latest.json")
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(payload, str):
            f.write(payload)
        else:
            json.dump(payload, f)
    return path


def payload(age_days, row_count=159):
    return {
        "generated_at": (NOW - timedelta(days=age_days)).isoformat(),
        "row_count": row_count,
        "rows": [{"stock_id": "2330"}] * row_count,
    }


class DecideTest(unittest.TestCase):
    def test_fresh_data_skips(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, payload(age_days=10))
            should_run, reason, age = cs.decide(path, now=NOW)
        self.assertFalse(should_run)
        self.assertAlmostEqual(age, 10.0)
        self.assertIn("略過", reason)

    def test_just_under_threshold_skips(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, payload(age_days=44.9))
            should_run, _reason, _age = cs.decide(path, now=NOW)
        self.assertFalse(should_run)

    def test_at_threshold_runs(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, payload(age_days=45))
            should_run, reason, age = cs.decide(path, now=NOW)
        self.assertTrue(should_run)
        self.assertAlmostEqual(age, 45.0)
        self.assertIn("45", reason)

    def test_old_data_runs(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, payload(age_days=59))
            should_run, _reason, _age = cs.decide(path, now=NOW)
        self.assertTrue(should_run)

    def test_zero_rows_runs_even_if_fresh(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, payload(age_days=1, row_count=0))
            should_run, reason, _age = cs.decide(path, now=NOW)
        self.assertTrue(should_run)
        self.assertIn("0", reason)

    def test_missing_file_runs(self):
        should_run, _reason, age = cs.decide("/nonexistent/factors_latest.json", now=NOW)
        self.assertTrue(should_run)
        self.assertIsNone(age)

    def test_corrupt_json_runs(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, "{not json")
            should_run, _reason, _age = cs.decide(path, now=NOW)
        self.assertTrue(should_run)

    def test_missing_generated_at_runs(self):
        data = payload(age_days=1)
        del data["generated_at"]
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, data)
            should_run, reason, _age = cs.decide(path, now=NOW)
        self.assertTrue(should_run)
        self.assertIn("generated_at", reason)

    def test_unparseable_generated_at_runs(self):
        data = payload(age_days=1)
        data["generated_at"] = "昨天"
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, data)
            should_run, _reason, _age = cs.decide(path, now=NOW)
        self.assertTrue(should_run)

    def test_missing_row_count_falls_back_to_rows(self):
        data = payload(age_days=1)
        del data["row_count"]
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, data)
            should_run, _reason, _age = cs.decide(path, now=NOW)
        self.assertFalse(should_run)

    def test_z_suffix_timestamp(self):
        data = payload(age_days=50)
        data["generated_at"] = data["generated_at"].replace("+00:00", "Z")
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, data)
            should_run, _reason, age = cs.decide(path, now=NOW)
        self.assertTrue(should_run)
        self.assertAlmostEqual(age, 50.0)


class MainTest(unittest.TestCase):
    def test_main_writes_github_output(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_payload(d, payload(age_days=0))
            out = os.path.join(d, "github_output")
            old = os.environ.get("GITHUB_OUTPUT")
            os.environ["GITHUB_OUTPUT"] = out
            try:
                # 以真實現在時間判斷：generated_at 用 NOW 造，改用 0 天前相對造法
                data = {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "row_count": 159,
                    "rows": [{}] * 159,
                }
                write_payload(d, data)
                rc = cs.main(["--path", path])
            finally:
                if old is None:
                    os.environ.pop("GITHUB_OUTPUT", None)
                else:
                    os.environ["GITHUB_OUTPUT"] = old
            self.assertEqual(rc, 0)
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "should_run=false")


if __name__ == "__main__":
    unittest.main()
