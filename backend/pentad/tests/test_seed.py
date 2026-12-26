"""预热种子的导出/还原：日期截断、BLOB、缺文件降级与已有表跳过。"""

from __future__ import annotations

import sqlite3

from pentad.application.seed import SeedStore, build
from pentad.composition import ensure_schemas


def _source(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    with conn:
        conn.execute(
            "INSERT INTO etfs (code, name, status) VALUES ('510300', '沪深300ETF', 'active')"
        )
        conn.executemany(
            "INSERT INTO trade_calendar (date) VALUES (?)",
            [("2026-01-05",), ("2026-01-06",)],
        )
        conn.executemany(
            "INSERT INTO etf_daily (date, code, close) VALUES (?, '510300', ?)",
            [("2026-01-05", 4.0), ("2026-01-06", 4.1)],
        )
        conn.execute(
            "INSERT INTO etf_shares (date, code, shares_yi) "
            "VALUES ('2026-01-05', '510300', 10.0)"
        )
        conn.execute(
            "INSERT INTO app_meta (key, value, updated_at) VALUES ('qfq_revision', 'q1', "
            "'2026-01-05 18:30:00')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO etf_category_option "
            "(value, label, description, sort_order, allow_industry, allow_board) "
            "VALUES ('broad', '宽基', '', 20, 0, 1)"
        )
        conn.execute(
            "INSERT INTO etf_category (code, category, industry, board) "
            "VALUES ('510300', 'broad', NULL, NULL)"
        )
        conn.execute(
            "INSERT INTO etf_industry_exposure (code, industry, weight) "
            "VALUES ('510300', 'finance', 1.0)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO etf_board_option "
            "(value, label, description, sort_order) VALUES ('star', '科创板宽基', '', 10)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO etf_board_industry_link (board, industry) "
            "VALUES ('star', 'semiconductor')"
        )
        conn.execute(
            "INSERT INTO fact_macro_split_daily "
            "(trade_date, split_event_count, split_etf_count, split_ratio_sum, split_ratio_max, "
            " split_event_count_20d, split_etf_count_20d, split_ratio_sum_20d, "
            " split_ratio_max_20d, generated_at) "
            "VALUES ('2026-01-05', 1, 1, 2.0, 2.0, 1, 1, 2.0, 2.0, '2026-01-05 18:30:00')"
        )
        conn.execute(
            "INSERT INTO fact_macro_split_event "
            "(trade_date, code, name, ratio, detected_at) "
            "VALUES ('2026-01-05', '510300', '沪深300ETF', 2.0, '2026-01-06 00:10:00')"
        )
    return conn


def test_build_and_restore_seed(tmp_path):
    src_path = tmp_path / "src.db"
    seed_dir = tmp_path / "seed"
    src = _source(src_path)
    src.close()

    info = build(src_path, seed_dir)
    assert info["cutoff"] == "2026-01-06"
    assert info["tables"]["etf_daily"]["rows"] == 2
    assert "fact_macro_daily" not in info["tables"]
    assert "fact_macro_split_daily" not in info["tables"]
    assert "ranking_detail_daily" not in info["tables"]
    assert "allweather_state_daily" not in info["tables"]

    target_path = tmp_path / "target.db"
    target = sqlite3.connect(target_path)
    target.row_factory = sqlite3.Row
    ensure_schemas(target)
    result = SeedStore(seed_dir).restore(target)

    assert result["cutoff"] == "2026-01-06"
    assert result["rows"] > 0
    assert target.execute("SELECT COUNT(*) FROM etf_daily").fetchone()[0] == 2
    assert target.execute("SELECT COUNT(*) FROM etf_industry_exposure").fetchone()[0] == 1
    assert target.execute("SELECT COUNT(*) FROM etf_category_option").fetchone()[0] == 6
    assert target.execute("SELECT COUNT(*) FROM etf_board_industry_link").fetchone()[0] >= 1
    assert target.execute(
        "SELECT value FROM app_meta WHERE key='qfq_revision'"
    ).fetchone()[0] == "q1"
    # 派生表不进入种子，应在种子恢复后由 NumPy 任务从源数据重建。
    assert target.execute("SELECT COUNT(*) FROM fact_macro_daily").fetchone()[0] == 0
    assert target.execute("SELECT COUNT(*) FROM ranking_detail_daily").fetchone()[0] == 0
    assert target.execute("SELECT COUNT(*) FROM allweather_state_daily").fetchone()[0] == 0
    target.close()


def test_restore_skips_missing_files(tmp_path):
    src_path = tmp_path / "src.db"
    seed_dir = tmp_path / "seed"
    src = _source(src_path)
    src.close()
    build(src_path, seed_dir)
    (seed_dir / "etf_daily.csv.gz").unlink()

    target = sqlite3.connect(tmp_path / "target.db")
    target.row_factory = sqlite3.Row
    ensure_schemas(target)
    result = SeedStore(seed_dir).restore(target)
    assert "缺失" in result["skipped"]
    assert target.execute("SELECT COUNT(*) FROM etf_daily").fetchone()[0] == 0
    target.close()


def test_restore_does_not_overwrite_existing_table(tmp_path):
    src_path = tmp_path / "src.db"
    seed_dir = tmp_path / "seed"
    src = _source(src_path)
    src.close()
    build(src_path, seed_dir)

    target = sqlite3.connect(tmp_path / "target.db")
    target.row_factory = sqlite3.Row
    ensure_schemas(target)
    with target:
        target.execute(
            "INSERT INTO etfs (code, name, status) VALUES ('512000', '证券ETF', 'active')"
        )
    result = SeedStore(seed_dir).restore(target)

    assert "etfs" in result["existing"]
    assert [row[0] for row in target.execute("SELECT code FROM etfs")] == ["512000"]
    target.close()
