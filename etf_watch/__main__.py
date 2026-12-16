from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .collector import (
    Http,
    daterange,
    fetch_sse_day,
    fetch_szse_history,
    reconcile_exchange_reference_shares,
    reconcile_periodic_shares,
    sync_holders,
    sync_navs,
    sync_periodic_shares,
    szse_url,
)
from .reference import DEFAULT_REFERENCE, import_reference, load_reference, SOURCES
from .storage import Database, export_dashboard

ROOT = Path(__file__).resolve().parent.parent


def default_dates(start: str | None, end: str | None):
    today = datetime.now(timezone(timedelta(hours=8))).date()
    end = end or today.isoformat()
    start = start or (today - timedelta(days=45)).isoformat()
    return start, end


def update(args) -> int:
    start, end = default_dates(args.start, args.end)
    http = Http(pause=args.pause)
    errors = []
    quality_messages = []
    stats = {"sse_rows": 0, "szse_rows": 0, "nav_rows": 0, "holder_rows": 0}

    with Database(args.db) as db:
        universe = db.rows("SELECT code, exchange FROM universe")
        codes = [row["code"] for row in universe]
        sse_codes = {row["code"] for row in universe if row["exchange"] == "SSE"}
        szse_codes = [row["code"] for row in universe if row["exchange"] == "SZSE"]
        if not universe and not args.skip_seed:
            result = import_reference(db, load_reference())
            print(f"Reference seed: {result['etfs']} ETFs, {result['holders']} complete holder rows")
            universe = db.rows("SELECT code, exchange FROM universe")
            codes = [row["code"] for row in universe]
            sse_codes = {row["code"] for row in universe if row["exchange"] == "SSE"}
            szse_codes = [row["code"] for row in universe if row["exchange"] == "SZSE"]
        run_id = db.start_run("update")

        for day in daterange(start, end):
            try:
                rows, meta = fetch_sse_day(http, day)
                selected = [row for row in rows if row.code in sse_codes]
                if rows:
                    missing = sorted(sse_codes - {row.code for row in selected})
                    if missing:
                        raise ValueError(f"SSE watchlist codes absent on {day}: {missing}")
                    db.upsert_shares(selected)
                    stats["sse_rows"] += len(selected)
                    print(f"SSE {day}: {len(selected)} watchlist ETFs ({meta['pages']} pages)")
            except Exception as exc:
                message = f"SSE {day}: {type(exc).__name__}: {exc}"
                print(message)
                errors.append(message)

        for code in szse_codes:
            try:
                def fetch_page(page, fund_code=code):
                    return http.json(
                        szse_url(fund_code, start, end, page),
                        "https://fund.szse.cn/market/product/list/etfList/index.html",
                    )

                rows = fetch_szse_history(fetch_page, code, start, end)
                db.upsert_shares(rows)
                stats["szse_rows"] += len(rows)
                print(f"SZSE {code}: {len(rows)} rows")
            except Exception as exc:
                message = f"SZSE {code}: {type(exc).__name__}: {exc}"
                print(message)
                errors.append(message)

        nav_result = sync_navs(db, http, codes, since=start)
        stats["nav_rows"] = nav_result["rows"]
        errors.extend(nav_result["errors"])

        share_reconciliation = reconcile_exchange_reference_shares(db)
        stats["exchange_reference_compared"] = share_reconciliation["compared"]
        stats["exchange_reference_mismatches"] = len(share_reconciliation["mismatches"])
        if share_reconciliation["mismatches"]:
            quality_messages.append(
                f"exchange/reference share mismatches: {len(share_reconciliation['mismatches'])}"
            )

        if args.holders:
            periodic_result = sync_periodic_shares(db, http, codes)
            stats["periodic_rows"] = periodic_result["rows"]
            errors.extend(periodic_result["errors"])
            reconciliation = reconcile_periodic_shares(db)
            stats["periodic_compared"] = reconciliation["compared"]
            stats["periodic_mismatches"] = len(reconciliation["mismatches"])
            if reconciliation["mismatches"]:
                quality_messages.append(
                    f"periodic share mismatches: {len(reconciliation['mismatches'])}"
                )
            holder_result = sync_holders(db, http, codes, periods=args.periods)
            stats["holder_rows"] = holder_result["rows"]
            errors.extend(holder_result["errors"])

        stats["errors"] = errors
        stats["quality_messages"] = quality_messages
        status = "partial" if errors or quality_messages else "success"
        message_parts = [f"{len(errors)} collection errors"]
        message_parts.extend(quality_messages)
        if not errors and not quality_messages:
            message_parts = ["all requested collections completed"]
        message = "; ".join(message_parts)
        db.finish_run(run_id, status, message, stats)
        data = export_dashboard(db, args.output, sources=SOURCES)
        print(f"Dashboard exported: {args.output}")
        print(f"Latest shares: {data['summary']['latest_share_date']}; run: {status}")

    if errors:
        print(f"Update incomplete: {len(errors)} error(s); see run record.", file=sys.stderr)
        return 1
    return 0


def seed(args) -> int:
    with Database(args.db) as db:
        run_id = db.start_run("reference_seed")
        result = import_reference(db, load_reference(args.input))
        conflicts = len(result["share_comparison"]["large_conflicts"])
        mismatches = len(result["holder_comparison"]["mismatches"])
        unmatched = len(result["holder_comparison"]["unmatched"])
        status = "partial" if conflicts or mismatches else "success"
        message = f"{conflicts} large share conflicts; {mismatches} holder mismatches; {unmatched} unmatched holder rows"
        db.finish_run(run_id, status, message, result)
        data = export_dashboard(db, args.output, sources=SOURCES)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"Exported {len(data['etfs'])} ETFs to {args.output}")
    return 1 if conflicts or mismatches else 0


def export(args) -> int:
    with Database(args.db) as db:
        data = export_dashboard(db, args.output, sources=SOURCES)
    print(f"Exported {len(data['etfs'])} ETFs to {args.output}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m etf_watch")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "etf_watch.db")
    subparsers = parser.add_subparsers(dest="command", required=True)

    update_parser = subparsers.add_parser("update", help="fetch, validate, store and export data")
    update_parser.add_argument("--start")
    update_parser.add_argument("--end")
    update_parser.add_argument("--holders", action="store_true")
    update_parser.add_argument("--periods", type=int, default=2)
    update_parser.add_argument("--pause", type=float, default=0.15)
    update_parser.add_argument(
        "--skip-seed", action="store_true",
        help="do not import the bundled reference snapshot into an empty universe",
    )
    update_parser.add_argument("--output", type=Path, default=ROOT / "web" / "data" / "data.js")
    update_parser.set_defaults(handler=update)

    seed_parser = subparsers.add_parser("seed", help="import the pinned cross-project reference snapshot")
    seed_parser.add_argument("--input", type=Path, default=DEFAULT_REFERENCE)
    seed_parser.add_argument("--output", type=Path, default=ROOT / "web" / "data" / "data.js")
    seed_parser.set_defaults(handler=seed)

    export_parser = subparsers.add_parser("export", help="rebuild web/data/data.js from SQLite")
    export_parser.add_argument("--output", type=Path, default=ROOT / "web" / "data" / "data.js")
    export_parser.set_defaults(handler=export)

    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
