#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""觸發式排程閘門：判斷五因子資料是否已久未更新、需要跑全量 build。

背景：GitHub 公開 repo 若 60 天沒有活動，排程（schedule）會被自動停用。
為節省 FinMind 額度，五因子不再平日每日全量更新，改為每週一、週四
輕量檢查一次：距上次成功更新 ≥45 天才跑全量 build_factors 並 commit
資料（commit 本身就是 repo 活動，可重置 60 天停用計時）；未達門檻直接
結束，不呼叫任何外部 API、不耗 FinMind 額度。45 天門檻留了約兩週緩衝，
全量跑失敗時下一次檢查（週一/週四）還來得及重跑。

判定要跑（should_run=true）的情況：
- 資料檔不存在或 JSON 解析失敗
- generated_at 欄位缺失或無法解析
- 資料列數為 0（row_count 為 0，或 rows 為空清單）
- 距 generated_at 已 ≥45 天

輸出：印出理由與天數；若環境變數 GITHUB_OUTPUT 存在，寫入
should_run=true/false 供 workflow 後續步驟的 if 條件使用。
本機執行時只印出，不寫檔。永遠以 exit 0 結束（閘門不是錯誤）。
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

STALE_DAYS = 45
DEFAULT_PATH = "data/factors_latest.json"


def parse_generated_at(value):
    """解析 generated_at（ISO 8601）；無法解析回 None。無時區視為 UTC。"""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def row_count_of(data):
    """取資料列數：優先 row_count，否則用 rows 長度；都沒有回 None。"""
    count = data.get("row_count")
    if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
        return count
    rows = data.get("rows")
    if isinstance(rows, list):
        return len(rows)
    return None


def decide(path=DEFAULT_PATH, stale_days=STALE_DAYS, now=None):
    """回傳 (should_run: bool, reason: str, age_days: float | None)。"""
    now = now or datetime.now(timezone.utc)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return True, f"資料檔不存在（{path}），需要跑全量", None
    except (OSError, ValueError) as e:
        return True, f"資料檔讀取/解析失敗（{e}），需要跑全量", None
    if not isinstance(data, dict):
        return True, "資料檔格式異常（非 JSON 物件），需要跑全量", None

    count = row_count_of(data)
    if count is None:
        return True, "資料列數欄位缺失（row_count/rows 皆無），需要跑全量", None
    if count == 0:
        return True, "資料列數為 0，需要跑全量恢復資料", None

    generated_at = parse_generated_at(data.get("generated_at"))
    if generated_at is None:
        return True, "generated_at 欄位缺失或無法解析，需要跑全量", None

    age_days = (now - generated_at).total_seconds() / 86400
    if age_days >= stale_days:
        return True, (
            f"距上次成功更新（{generated_at.isoformat()}）已 {age_days:.1f} 天"
            f"（≥{stale_days} 天門檻），需要跑全量以免排程被停用"
        ), age_days
    return False, (
        f"距上次成功更新（{generated_at.isoformat()}）僅 {age_days:.1f} 天"
        f"（<{stale_days} 天門檻），略過全量、不耗 FinMind 額度"
    ), age_days


def main(argv=None):
    p = argparse.ArgumentParser(description="五因子觸發式排程閘門檢查")
    p.add_argument("--path", default=DEFAULT_PATH, help="資料檔路徑")
    p.add_argument("--stale-days", type=float, default=STALE_DAYS,
                   help="距上次成功更新達幾天才跑全量（預設 45）")
    args = p.parse_args(argv)

    should_run, reason, _age = decide(args.path, args.stale_days)
    print(f"should_run={'true' if should_run else 'false'}：{reason}")

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as f:
            f.write(f"should_run={'true' if should_run else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
