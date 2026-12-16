from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .core import SharePoint, change_summary

HOLDERS_DDL = """
CREATE TABLE IF NOT EXISTS holders (
    code TEXT NOT NULL,
    report_date TEXT NOT NULL,
    rank INTEGER NOT NULL,
    holder_name TEXT NOT NULL,
    hold_amount REAL NOT NULL,
    hold_ratio REAL NOT NULL,
    raw_ratio REAL,
    holder_group TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY(code, report_date, holder_name, source)
);
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS universe (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    exchange TEXT NOT NULL,
    index_name TEXT NOT NULL DEFAULT '',
    list_type TEXT NOT NULL,
    evidence_report_date TEXT,
    evidence_holder_name TEXT,
    source TEXT NOT NULL DEFAULT 'manual',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shares (
    code TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    source TEXT NOT NULL,
    shares REAL NOT NULL CHECK(shares >= 0),
    name TEXT NOT NULL DEFAULT '',
    source_value TEXT NOT NULL DEFAULT '',
    source_unit TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY(code, trade_date, source)
);
CREATE INDEX IF NOT EXISTS idx_shares_code_date ON shares(code, trade_date);
CREATE TABLE IF NOT EXISTS periodic_shares (
    code TEXT NOT NULL,
    report_date TEXT NOT NULL,
    shares REAL NOT NULL,
    source TEXT NOT NULL,
    source_value TEXT,
    PRIMARY KEY(code, report_date, source)
);
CREATE TABLE IF NOT EXISTS navs (
    code TEXT NOT NULL,
    nav_date TEXT NOT NULL,
    nav REAL NOT NULL CHECK(nav > 0),
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY(code, nav_date, source)
);
__HOLDERS_TABLE__
CREATE INDEX IF NOT EXISTS idx_holders_report ON holders(code, report_date);
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT,
    check_date TEXT,
    check_type TEXT NOT NULL,
    valid INTEGER,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    job TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    stats TEXT NOT NULL DEFAULT '{}'
);
""".replace("__HOLDERS_TABLE__", HOLDERS_DDL)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        legacy_holders = self._holders_need_source_key()
        legacy_has_raw_ratio = False
        if legacy_holders:
            legacy_columns = {
                row[1] for row in self.conn.execute("PRAGMA table_info(holders)")
            }
            legacy_has_raw_ratio = "raw_ratio" in legacy_columns
            self.conn.execute("DROP INDEX IF EXISTS idx_holders_report")
            self.conn.execute("ALTER TABLE holders RENAME TO holders_legacy")
        self.conn.executescript(SCHEMA)
        if legacy_holders:
            raw_ratio_source = "raw_ratio" if legacy_has_raw_ratio else "hold_ratio"
            self.conn.execute(f"""
                INSERT OR IGNORE INTO holders(code,report_date,rank,holder_name,
                    hold_amount,hold_ratio,raw_ratio,holder_group,source,fetched_at)
                SELECT code,report_date,rank,holder_name,hold_amount,hold_ratio,
                    {raw_ratio_source},holder_group,source,fetched_at FROM holders_legacy
            """)
            self.conn.execute("DROP TABLE holders_legacy")
        holder_columns = {
            row[1] for row in self.conn.execute("PRAGMA table_info(holders)")
        }
        if "raw_ratio" not in holder_columns:
            self.conn.execute("ALTER TABLE holders ADD COLUMN raw_ratio REAL")
        self.conn.execute("UPDATE holders SET raw_ratio=hold_ratio WHERE raw_ratio IS NULL")
        self.conn.commit()

    def _holders_need_source_key(self) -> bool:
        exists = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='holders'"
        ).fetchone()
        if not exists:
            return False
        primary_key = [
            row[1] for row in self.conn.execute("PRAGMA table_info(holders)") if row[5]
        ]
        return primary_key != ["code", "report_date", "holder_name", "source"]

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def one(self, sql: str, params=()):
        return self.conn.execute(sql, params).fetchone()

    def rows(self, sql: str, params=()) -> list[dict]:
        cursor = self.conn.execute(sql, params)
        columns = [item[0] for item in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def upsert_universe(self, items: Iterable[dict]):
        now = utc_now()
        self.conn.executemany("""
            INSERT INTO universe(code,name,exchange,index_name,list_type,
                evidence_report_date,evidence_holder_name,source,updated_at)
            VALUES(:code,:name,:exchange,:index_name,:list_type,
                :evidence_report_date,:evidence_holder_name,:source,:updated_at)
            ON CONFLICT(code) DO UPDATE SET
                name=excluded.name, exchange=excluded.exchange,
                index_name=excluded.index_name, list_type=excluded.list_type,
                evidence_report_date=excluded.evidence_report_date,
                evidence_holder_name=excluded.evidence_holder_name,
                source=excluded.source, updated_at=excluded.updated_at
        """, [{
            "code": x["code"], "name": x.get("name", ""),
            "exchange": x["exchange"], "index_name": x.get("index_name", ""),
            "list_type": x["list_type"],
            "evidence_report_date": x.get("evidence_report_date"),
            "evidence_holder_name": x.get("evidence_holder_name"),
            "source": x.get("source", "manual"), "updated_at": now,
        } for x in items])
        self.conn.commit()

    def upsert_shares(self, items: Iterable[SharePoint]):
        now = utc_now()
        self.conn.executemany("""
            INSERT INTO shares(code,trade_date,source,shares,name,source_value,
                source_unit,fetched_at)
            VALUES(:code,:trade_date,:source,:shares,:name,:source_value,
                :source_unit,:fetched_at)
            ON CONFLICT(code,trade_date,source) DO UPDATE SET
                shares=excluded.shares, name=excluded.name,
                source_value=excluded.source_value, source_unit=excluded.source_unit,
                fetched_at=excluded.fetched_at
        """, [{
            **vars(x), "fetched_at": now,
        } for x in items])
        self.conn.commit()

    def upsert_periodic_shares(self, items: Iterable[dict]):
        self.conn.executemany("""
            INSERT INTO periodic_shares(code,report_date,shares,source,source_value)
            VALUES(:code,:report_date,:shares,:source,:source_value)
            ON CONFLICT(code,report_date,source) DO UPDATE SET
                shares=excluded.shares, source_value=excluded.source_value
        """, items)
        self.conn.commit()

    def upsert_navs(self, items: Iterable[dict]):
        now = utc_now()
        self.conn.executemany("""
            INSERT INTO navs(code,nav_date,nav,source,fetched_at)
            VALUES(:code,:nav_date,:nav,:source,:fetched_at)
            ON CONFLICT(code,nav_date,source) DO UPDATE SET
                nav=excluded.nav, fetched_at=excluded.fetched_at
        """, [{
            "code": x["code"], "nav_date": x["date"], "nav": x["nav"],
            "source": x.get("source", "eastmoney"), "fetched_at": now,
        } for x in items])
        self.conn.commit()

    def upsert_holders(self, items: Iterable[dict]):
        now = utc_now()
        self.conn.executemany("""
            INSERT INTO holders(code,report_date,rank,holder_name,hold_amount,
                hold_ratio,raw_ratio,holder_group,source,fetched_at)
            VALUES(:code,:report_date,:rank,:holder_name,:hold_amount,:hold_ratio,
                COALESCE(:raw_ratio,:hold_ratio),:group,:source,:fetched_at)
            ON CONFLICT(code,report_date,holder_name,source) DO UPDATE SET
                rank=excluded.rank, hold_amount=excluded.hold_amount,
                hold_ratio=excluded.hold_ratio,
                raw_ratio=COALESCE(:raw_ratio,holders.raw_ratio),
                holder_group=excluded.holder_group,
                source=excluded.source, fetched_at=excluded.fetched_at
        """, [{
            **x, "raw_ratio": x.get("raw_ratio"),
            "fetched_at": now,
        } for x in items])
        self.conn.commit()

    def add_check(self, code, check_date, check_type, valid, details):
        self.conn.execute("""
            INSERT INTO checks(code,check_date,check_type,valid,details,created_at)
            VALUES(?,?,?,?,?,?)
        """, (code, check_date, check_type, valid,
              json.dumps(details, ensure_ascii=False), utc_now()))
        self.conn.commit()

    def start_run(self, job: str) -> int:
        cursor = self.conn.execute(
            "INSERT INTO runs(started_at,job,status) VALUES(?,?,?)",
            (utc_now(), job, "running"),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def finish_run(self, run_id: int, status: str, message: str = "", stats=None):
        self.conn.execute("""
            UPDATE runs SET finished_at=?,status=?,message=?,stats=? WHERE id=?
        """, (utc_now(), status, message, json.dumps(stats or {}, ensure_ascii=False), run_id))
        self.conn.commit()


def _deduplicate_holders(rows: list[dict]) -> list[dict]:
    grouped: dict[tuple, dict] = {}
    for row in rows:
        name = (row["holder_name"] or "").strip()
        if not name:
            continue
        key = (
            row["report_date"], row["rank"],
            round(row["hold_amount"], 2), round(row["hold_ratio"], 4),
        )
        current = grouped.get(key)
        if current is None:
            grouped[key] = {
                **row,
                "holder_name": name,
                "aliases": [],
                "sources": [row["source"]],
            }
            continue
        if len(name) > len(current["holder_name"]):
            current["aliases"].append(current["holder_name"])
            current["holder_name"] = name
        elif name != current["holder_name"]:
            current["aliases"].append(name)
        if row["source"] not in current["sources"]:
            current["sources"].append(row["source"])
        if row["holder_group"] and not current["holder_group"]:
            current["holder_group"] = row["holder_group"]
        current["aliases"] = sorted(set(current["aliases"]) - {current["holder_name"]})
        current["sources"] = sorted(set(current["sources"]))
    result = list(grouped.values())
    for row in result:
        row["aliases"] = sorted(set(row["aliases"]) - {row["holder_name"]})
    result.sort(key=lambda row: row["rank"])
    result.sort(key=lambda row: row["report_date"], reverse=True)
    return result


def build_dashboard(db: Database, sources: list[dict] | None = None) -> dict:
    universe = db.rows("SELECT * FROM universe ORDER BY index_name, code")
    all_shares = db.rows("""
        SELECT * FROM shares ORDER BY code, trade_date,
            CASE WHEN source IN ('sse','szse') THEN 0 ELSE 1 END,
            fetched_at DESC
    """)
    all_navs = db.rows("SELECT * FROM navs ORDER BY code, nav_date")
    all_holders = db.rows("""
        SELECT * FROM holders
        ORDER BY code, report_date DESC, rank
    """)
    shares_by_code: dict[str, list[SharePoint]] = {}
    seen_dates = set()
    for row in all_shares:
        key = (row["code"], row["trade_date"])
        if key in seen_dates:
            continue
        seen_dates.add(key)
        shares_by_code.setdefault(row["code"], []).append(SharePoint(
            code=row["code"], trade_date=row["trade_date"], shares=row["shares"],
            name=row["name"], source=row["source"], source_value=row["source_value"],
            source_unit=row["source_unit"],
        ))
    navs_by_code: dict[str, dict[str, float]] = {}
    for row in all_navs:
        navs_by_code.setdefault(row["code"], {})[row["nav_date"]] = row["nav"]
    holders_by_code: dict[str, list[dict]] = {}
    for row in all_holders:
        holders_by_code.setdefault(row["code"], []).append(row)
    for code, rows in holders_by_code.items():
        holders_by_code[code] = _deduplicate_holders(rows)

    etfs = []
    for item in universe:
        code = item["code"]
        series = shares_by_code.get(code, [])
        latest_date = series[-1].trade_date if series else None
        change = change_summary(series, navs_by_code.get(code, {}), latest_date) if series else None
        etfs.append({
            **item,
            "name": series[-1].name or item["name"] if series else item["name"],
            "latest": change,
            "history": [[p.trade_date, p.shares] for p in series[-260:]],
            "disclosed_holders": holders_by_code.get(code, []),
        })

    dated = [x["latest"]["date"] for x in etfs if x["latest"]]
    latest_date = max(dated) if dated else None
    current = [x["latest"] for x in etfs if x["latest"]]
    deltas = [x["share_delta"] for x in current if x["share_delta"] is not None]
    flows = [x["net_amount"] for x in current if x["net_amount"] is not None]
    latest_run = db.rows("""
        SELECT started_at,finished_at,job,status,message,stats FROM runs
        ORDER BY id DESC LIMIT 1
    """)
    run = latest_run[0] if latest_run else None
    if run:
        run["stats"] = json.loads(run["stats"] or "{}")
    quality = {
        "missing_nav": sum(
            x["previous_date"] is not None and x["nav"] is None for x in current
        ),
        "stale_nav": sum("stale_nav" in x["quality"] for x in current),
        "suspected_corporate_action": sum(x["suspected_corporate_action"] for x in current),
        "multi_day_changes": sum(bool(x["multi_day"]) for x in current),
        "stale_vs_latest_exchange_date": sum(x["date"] != latest_date for x in current),
    }
    checks = db.rows("""
        SELECT code,check_date,check_type,valid,details,created_at FROM checks
        ORDER BY id DESC LIMIT 100
    """)
    return {
        "meta": {
            "generated_at": utc_now(),
            "disclosure_scope": "top_ten_visible_only",
            "share_unit": "份",
            "flow_unit": "元",
            "actual_holdings_note": "仅为半年报/年报前十大持有人中可见的国家队记录，不是每日完整持仓。",
            "proxy_note": "宽基观察池的份额变化是市场申赎代理指标，不能等同于中央汇金买卖。",
            "absence_note": "上一报告期未进入前十名，只能表述为上期前十未见，不能推断清仓。",
        },
        "summary": {
            "latest_share_date": latest_date,
            "etf_count": len(etfs),
            "with_shares": len(current),
            "total_shares": sum(x["shares"] for x in current) if current else None,
            "share_delta": sum(deltas) if deltas and len(deltas) == len(current) else None,
            "share_delta_covered": len(deltas),
            "share_delta_total": len(current),
            "net_amount": sum(flows) if flows and len(flows) == len(current) else None,
            "net_amount_covered": len(flows),
            "net_amount_total": len(current),
        },
        "quality": quality,
        "run": run,
        "etfs": etfs,
        "checks": checks,
        "sources": sources or [],
    }


def export_dashboard(db: Database, output: Path | str, sources: list[dict] | None = None):
    data = build_dashboard(db, sources=sources)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if output.suffix == ".js":
        serialized = "window.ETF_WATCH_DATA=" + serialized + ";\n"
    output.write_text(serialized, encoding="utf-8")
    return data
