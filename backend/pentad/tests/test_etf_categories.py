"""ETF 静态分类清单：CSV 快照、同步落库、迁移与只读查询。"""

from __future__ import annotations

import sqlite3

from pentad.application.queries.etf_category_config import category_config
from pentad.composition import build_readers, ensure_schemas
from pentad.finance.classification.repositories import categories as repo


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    return conn


def _insert_etfs(conn: sqlite3.Connection, codes: list[tuple[str, str]]) -> None:
    with conn:
        conn.executemany(
            "INSERT INTO etfs (code, name, fund_type, status) VALUES (?, ?, '指数型-股票', 'active')",
            codes,
        )


def test_static_csv_contains_full_current_classification() -> None:
    items = repo.load_static_categories()
    by_code = {item.code: item for item in items}
    assert len(items) == 1915
    assert len(by_code) == 1915
    assert by_code["512480"] == repo.StaticCategory("512480", "industry_theme", "semiconductor", None)
    assert by_code["158122"] == repo.StaticCategory("158122", "industry_theme", "computer", "chinext")
    assert by_code["158108"] == repo.StaticCategory("158108", "industry_theme", "new_energy", "chinext")
    assert by_code["159915"] == repo.StaticCategory("159915", "broad", None, "chinext")
    assert by_code["588000"] == repo.StaticCategory("588000", "broad", None, "star")
    assert by_code["159780"] == repo.StaticCategory("159780", "broad", None, "star_chinext")
    assert by_code["510300"] == repo.StaticCategory("510300", "broad", None, None)
    assert by_code["513130"] == repo.StaticCategory("513130", "cross_border", None, None)
    assert by_code["515500"] == repo.StaticCategory("515500", "other", None, None)
    assert all(
        item.industry is not None for item in items if item.category == "industry_theme"
    )


def test_sync_static_categories_populates_existing_and_is_idempotent() -> None:
    conn = _conn()
    _insert_etfs(
        conn,
        [
            ("512480", "半导体ETF"),
            ("510300", "沪深300ETF"),
            ("159915", "创业板ETF"),
            ("513130", "恒生科技ETF"),
            ("999999", "新发算力ETF"),
        ],
    )
    first = repo.sync_static_categories(conn)
    assert first["synced"] == 4
    assert first["inserted"] == 4
    assert first["updated"] == 0
    assert first["removed"] == 0
    assert conn.execute("SELECT COUNT(*) FROM etf_category").fetchone()[0] == 4
    assert conn.execute(
        "SELECT COUNT(*) FROM etf_category WHERE code='999999'"
    ).fetchone()[0] == 0
    rev_after_first = repo.category_revision(conn)
    second = repo.sync_static_categories(conn)
    assert second["changed"] == 0
    assert repo.category_revision(conn) == rev_after_first

    summary = repo.summary(conn)
    assert summary["total"] == 5
    assert summary["active"] == 5
    assert summary["classified"] == 4
    assert summary["unclassified"] == 1
    assert summary["active_classified"] == 4
    assert summary["active_unclassified"] == 1
    assert "confirmed" not in summary and "unmarked" not in summary
    assert summary["category_counts"]["industry_theme"] == 1
    assert summary["category_counts"]["broad"] == 2
    assert summary["category_counts"]["cross_border"] == 1
    assert summary["industry_counts"]["semiconductor"] == 1
    assert summary["board_counts"] == {"star": 0, "chinext": 1, "star_chinext": 0}

    response = repo.list_categories(conn=conn)
    assert "rules" not in response
    assert len(response["industries"]) == 18
    assert len(response["boards"]) == 3
    by_code = {row["code"]: row for row in response["rows"]}
    assert by_code["999999"]["category"] is None
    row = by_code["159915"]
    assert row["category"] == "broad" and row["board"] == "chinext"
    assert row["board_label"] == "创业板宽基"
    assert "source" not in row and "suggested_category" not in row
    assert "confirmed_at" not in row and "note" not in row
    conn.close()


def test_list_categories_filters_paginates_and_searches() -> None:
    conn = _conn()
    _insert_etfs(
        conn,
        [
            ("512480", "半导体ETF"),
            ("510300", "沪深300ETF"),
            ("159915", "创业板ETF"),
            ("513130", "恒生科技ETF"),
            ("158078", "创业板电池ETF"),
            ("588000", "科创50ETF"),
        ],
    )
    repo.sync_static_categories(conn)

    by_category = repo.list_categories(category="industry_theme", conn=conn)
    assert by_category["total"] == 2
    assert {row["code"] for row in by_category["rows"]} == {"512480", "158078"}

    by_industry = repo.list_categories(industry="new_energy", conn=conn)
    assert [row["code"] for row in by_industry["rows"]] == ["158078"]

    by_board = repo.list_categories(board="star", conn=conn)
    assert [row["code"] for row in by_board["rows"]] == ["588000"]

    queried = repo.list_categories(q="电池", conn=conn)
    assert [row["code"] for row in queried["rows"]] == ["158078"]

    first = repo.list_categories(page=1, page_size=2, conn=conn)
    second = repo.list_categories(page=2, page_size=2, conn=conn)
    assert first["total"] == 6 and second["total"] == 6
    assert len(first["rows"]) == 2 and len(second["rows"]) == 2
    assert [row["code"] for row in first["rows"]] == ["158078", "159915"]
    assert [row["code"] for row in second["rows"]] == ["510300", "512480"]
    conn.close()


def test_unclassified_summary_and_active_filter() -> None:
    conn = _conn()
    _insert_etfs(
        conn,
        [
            ("512480", "半导体ETF"),
            ("999998", "新发未分类ETF"),
            ("999997", "已退市未分类ETF"),
        ],
    )
    with conn:
        conn.execute("UPDATE etfs SET status='delisted' WHERE code='999997'")
    repo.sync_static_categories(conn)

    summary = repo.summary(conn)
    assert summary["total"] == 3
    assert summary["active"] == 2
    assert summary["delisted"] == 1
    assert summary["classified"] == 1
    assert summary["unclassified"] == 2
    assert summary["active_classified"] == 1
    assert summary["active_unclassified"] == 1

    filtered = repo.list_categories(unclassified=True, conn=conn)
    assert filtered["total"] == 1
    assert [row["code"] for row in filtered["rows"]] == ["999998"]
    assert filtered["rows"][0]["category"] is None

    row = repo.list_categories(q="999998", conn=conn)["rows"][0]
    assert row["category"] is None
    conn.close()


def test_sync_static_categories_preserves_existing_edits() -> None:
    conn = _conn()
    _insert_etfs(conn, [("512480", "半导体ETF"), ("510300", "沪深300ETF")])
    repo.sync_static_categories(conn)
    with conn:
        conn.execute("DELETE FROM etf_data_change")
        conn.execute(
            "UPDATE etf_category SET category='other', industry=NULL WHERE code='512480'"
        )
    rev_before = repo.category_revision(conn)
    result = repo.sync_static_categories(conn)
    assert result["updated"] == 0
    assert repo.category_revision(conn) == rev_before
    row = conn.execute(
        "SELECT category, industry FROM etf_category WHERE code='512480'"
    ).fetchone()
    assert tuple(row) == ("other", None)
    conn.close()


def test_ensure_schema_migrates_legacy_category_table_and_drops_rules() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    with conn:
        conn.executescript(
            "CREATE TABLE etfs (code TEXT PRIMARY KEY, name TEXT NOT NULL, fund_type TEXT, "
            "list_date TEXT, track_index TEXT, status TEXT NOT NULL DEFAULT 'active', "
            "last_seen_at TEXT, delisted_at TEXT, updated_at TEXT);"
            "CREATE TABLE etf_category (code TEXT PRIMARY KEY, category TEXT NOT NULL, "
            "source TEXT NOT NULL DEFAULT 'manual', note TEXT, confirmed_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL);"
            "CREATE TABLE etf_category_rule (id INTEGER PRIMARY KEY, pattern TEXT);"
            "CREATE TABLE app_meta (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT);"
            "INSERT INTO etfs(code, name, fund_type, status) VALUES "
            "('512480', '半导体ETF', '指数型-股票', 'active'),"
            "('159915', '创业板ETF易方达', '指数型-股票', 'active');"
            "INSERT INTO etf_category(code, category, source, confirmed_at, updated_at) VALUES "
            "('512480', 'industry_theme', 'bootstrap', '2025-01-01 00:00:00', '2025-01-01 00:00:00'),"
            "('159915', 'broad', 'bootstrap', '2025-01-01 00:00:00', '2025-01-01 00:00:00');"
            "INSERT INTO app_meta(key, value, updated_at) VALUES "
            "('etf_category_bootstrapped_at', '2025-01-01 00:00:00', '2025-01-01 00:00:00');"
        )
    ensure_schemas(conn)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(etf_category)")}
    assert columns == {"code", "category", "industry", "board"}
    tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert "etf_category_rule" not in tables
    assert conn.execute(
        "SELECT COUNT(*) FROM app_meta WHERE key='etf_category_bootstrapped_at'"
    ).fetchone()[0] == 0
    industry = conn.execute(
        "SELECT industry FROM etf_category WHERE code='512480'"
    ).fetchone()[0]
    assert industry == "semiconductor"
    broad = conn.execute(
        "SELECT industry, board FROM etf_category WHERE code='159915'"
    ).fetchone()
    assert broad[0] is None and broad[1] == "chinext"
    conn.close()


def test_static_industry_exposures_cover_all_industry_theme_etfs() -> None:
    from pentad.finance.classification.repositories import exposures as exposure_repo

    category_items = {
        item.code: item for item in repo.load_static_categories()
    }
    exposures = exposure_repo.load_static_exposures()
    by_code: dict[str, dict[str, float]] = {}
    for item in exposures:
        by_code.setdefault(item.code, {})[item.industry] = item.weight
    industry_theme_codes = {
        code for code, item in category_items.items() if item.category == "industry_theme"
    }
    assert set(by_code) == industry_theme_codes
    for code, weights in by_code.items():
        assert abs(sum(weights.values()) - 1.0) < 1e-6
        primary = category_items[code].industry
        assert primary in weights
        assert weights[primary] == max(weights.values())
    assert by_code["588010"]["semiconductor"] == 0.30
    assert by_code["588010"]["resources"] == 0.40

    conn = _conn()
    _insert_etfs(conn, [("588010", "科创新材料ETF博时"), ("512480", "半导体ETF")])
    repo.sync_static_categories(conn)
    rows = conn.execute(
        "SELECT industry, weight FROM etf_industry_exposure WHERE code='588010' ORDER BY industry"
    ).fetchall()
    assert {row["industry"]: row["weight"] for row in rows} == {
        "manufacturing": 0.10,
        "new_energy": 0.20,
        "resources": 0.40,
        "semiconductor": 0.30,
    }
    again = exposure_repo.sync_static_exposures(conn)
    assert again["changed"] == 0
    conn.close()


def test_exposure_read_model_and_category_config() -> None:
    from pentad.finance.classification.repositories import exposures as exposure_repo

    conn = _conn()
    _insert_etfs(
        conn,
        [
            ("588010", "科创新材料ETF博时"),
            ("512480", "半导体ETF"),
            ("510300", "沪深300ETF"),
        ],
    )
    repo.sync_static_categories(conn)
    page = exposure_repo.list_industry_exposures(conn=conn)
    assert page["summary"] == {
        "total": 2,
        "multi": 1,
        "single": 1,
        "exposure_rows": 5,
        "industries_covered": 4,
    }
    assert [row["code"] for row in page["rows"]] == ["588010", "512480"]
    assert page["rows"][0]["multi"] is True
    assert {item["industry"]: item["weight"] for item in page["rows"][0]["exposures"]} == {
        "resources": 0.40,
        "semiconductor": 0.30,
        "new_energy": 0.20,
        "manufacturing": 0.10,
    }
    semi = exposure_repo.list_industry_exposures(industry="semiconductor", conn=conn)
    assert {row["code"] for row in semi["rows"]} == {"588010", "512480"}
    multi = exposure_repo.list_industry_exposures(multi_only=True, conn=conn)
    assert [row["code"] for row in multi["rows"]] == ["588010"]

    config = category_config(build_readers(), conn)
    assert config["static"]["category_rows"] == 1915
    assert config["static"]["industry_theme_codes"] == 2
    assert config["static"]["exposure_codes"] == 2
    assert config["static"]["exposure_rows"] == 5
    assert config["static"]["multi_codes"] == 1
    assert config["static"]["single_codes"] == 1
    assert config["static"]["pending_changes"] == 1
    assert config["rules"]["attack_rule_version"] == "core8-t1-v13"
    assert config["rules"]["split_exposure_threshold"] == 0.30
    assert config["rules"]["split_industry_penalty"] == 0.20
    assert config["rules"]["board_split_penalty"] == 0.20
    assert config["large_broad_count"] == 1
    conn.close()
