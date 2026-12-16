from __future__ import annotations

import gzip
import json
from pathlib import Path

from .collector import _check_report_ratio
from .core import SharePoint, is_quarter_end, normalize_holder, parse_number
from .storage import Database
from .universe import TARGETS

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REFERENCE = ROOT / "data" / "reference_snapshot.json.gz"
FLOW_COMMIT = "24b7e9e41c710e325f136644dc8616da630a9c9e"
RADAR_COMMIT = "4bcc8dc293ca030fbe180a9cacff80e7e1e44c28"
NATIONAL_COMMIT = "431b54822fc48c4506c48c21fba53ab88c46db30"

SOURCES = [
    {
        "id": "sse",
        "name": "上海证券交易所 ETF 规模数据",
        "url": "https://query.sse.com.cn/commonQuery.do",
        "usage": "沪市日度份额，TOT_VOL 由万份换算为份",
    },
    {
        "id": "szse",
        "name": "深圳证券交易所基金规模数据",
        "url": "https://fund.szse.cn/market/product/list/etfList/index.html",
        "usage": "深市日度份额，current_size 由万份换算为份",
    },
    {
        "id": "eastmoney",
        "name": "东方财富基金净值与份额变动",
        "url": "https://fundf10.eastmoney.com/gmbd_510300.html",
        "usage": "单位净值、定期报告期末总份额；定期份额亿份换算为份",
    },
    {
        "id": "sina",
        "name": "新浪基金持有人数据",
        "url": "https://finance.sina.com.cn/fundInfo/view/FundInfo_JJCYR.php?symbol=510300",
        "usage": "基金定期报告前十名持有人；以页面实际列出的报告期为准",
    },
    {
        "id": "reference_flow_cache",
        "name": "wwww1998/national-team-etf-flow 参考快照",
        "url": f"https://raw.githubusercontent.com/wwww1998/national-team-etf-flow/{FLOW_COMMIT}/_broad_shares_cache.json",
        "usage": "第三方宽基日度份额缓存，不是本轮交易所直采；仅保留快照覆盖区间",
        "commit": FLOW_COMMIT,
    },
    {
        "id": "reference_etf_radar",
        "name": "H-Jett/etf-radar 参考快照",
        "url": f"https://raw.githubusercontent.com/H-Jett/etf-radar/{RADAR_COMMIT}/docs/data/etfs.json",
        "usage": "2026-12-15 份额与2025年年度报告前十名持有人；报告期异常记录不入库",
        "commit": RADAR_COMMIT,
    },
    {
        "id": "reference_national_csv",
        "name": "kitaki-Ciallo/etf-national-tracker 持有人清单",
        "url": f"https://raw.githubusercontent.com/kitaki-Ciallo/etf-national-tracker/{NATIONAL_COMMIT}/national_team_etfs.csv",
        "usage": "仅用于逐条交叉核对持有人名称、份额和占比，不覆盖正式持有人记录",
        "commit": NATIONAL_COMMIT,
    },
]


def load_reference(path: Path | str = DEFAULT_REFERENCE) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def import_reference(db: Database, data: dict) -> dict:
    curated = {row[0]: row for row in TARGETS}
    flow = data["flow"]
    radar = data["radar"]
    radar_by_code = {item["code"]: item for item in radar["etfs"]}
    verified_radar = {
        code: item for code, item in radar_by_code.items()
        if any(normalize_holder(str(h.get("name") or "")) for h in item.get("all_holders") or [])
    }
    codes = set(curated) | set(flow["names"]) | set(radar_by_code)

    national_names = {
        row["ts_code"][:6]: row.get("name", "") for row in data.get("national_holders", [])
    }
    universe = []
    for code in sorted(codes):
        fixed = curated.get(code)
        exchange = (
            fixed[2] if fixed else flow["exchanges"].get(code)
            or radar_by_code.get(code, {}).get("exchange", "").upper()
        )
        if exchange == "sh":
            exchange = "SSE"
        elif exchange == "sz":
            exchange = "SZSE"
        index_name = (
            fixed[3] if fixed else flow["indexes"].get(code, "")
            or radar_by_code.get(code, {}).get("index_name", "")
        )
        name = (
            fixed[1] if fixed else flow["names"].get(code, "")
            or radar_by_code.get(code, {}).get("name", "")
            or national_names.get(code, "")
        )
        evidence_date = None
        evidence_name = None
        item = verified_radar.get(code)
        if item and is_quarter_end(str(item.get("report_date") or "")):
            evidence_date = item["report_date"]
            evidence_name = next(
                (h["name"] for h in item.get("all_holders") or [] if normalize_holder(h["name"])),
                None,
            )
        universe.append({
            "code": code,
            "name": name,
            "exchange": exchange,
            "index_name": index_name,
            "list_type": (
                "broad_proxy" if code in flow["names"] or fixed
                else "disclosed_national_team" if code in verified_radar
                else "reference_screen_only"
            ),
            "evidence_report_date": evidence_date,
            "evidence_holder_name": evidence_name,
            "source": "curated_and_reference_snapshot",
        })
    db.upsert_universe(universe)

    share_rows = []
    for code, rows in flow["shares"].items():
        if code not in codes:
            continue
        name = flow["names"].get(code, "")
        for trade_date, shares in rows:
            value = parse_number(shares)
            if value is None or value < 0:
                raise ValueError(f"invalid flow share: {code} {trade_date} {shares!r}")
            share_rows.append(SharePoint(
                code=code, trade_date=trade_date, shares=value, name=name,
                source="reference_flow_cache", source_value=str(shares), source_unit="份",
            ))
    db.upsert_shares(share_rows)

    latest_date = radar.get("trade_date")
    radar_share_rows = []
    holder_rows = []
    invalid_reports = []
    derived_report_shares_excluded = 0
    for code, item in radar_by_code.items():
        if code not in codes:
            continue
        total_share = parse_number(item.get("total_share"))
        if latest_date and total_share is not None and total_share > 0:
            radar_share_rows.append(SharePoint(
                code=code, trade_date=latest_date, shares=total_share,
                name=item.get("name", ""), source="reference_etf_radar",
                source_value=str(item["total_share"]), source_unit="份",
            ))
        report_date = str(item.get("report_date") or "")
        if report_date and is_quarter_end(report_date):
            if parse_number(item.get("report_share")) is not None:
                derived_report_shares_excluded += 1
            for rank, holder in enumerate(item.get("all_holders") or [], 1):
                amount = parse_number(holder.get("amount"))
                ratio = parse_number(holder.get("ratio"))
                holder_name = str(holder.get("name") or "").strip()
                if not holder_name or amount is None or ratio is None:
                    raise ValueError(f"invalid radar holder: {code} {holder!r}")
                holder_rows.append({
                    "code": code, "report_date": report_date,
                    "rank": int(holder.get("rank") or rank),
                    "holder_name": holder_name, "hold_amount": amount,
                    "hold_ratio": ratio, "group": normalize_holder(holder_name),
                    "source": "reference_etf_radar",
                })
        elif report_date:
            invalid_reports.append({
                "code": code, "report_date": report_date,
                "reason": "not_a_quarter_end_report_period",
            })
    db.upsert_shares(radar_share_rows)
    # radar.report_share is derived from selected holder amounts / ratios,
    # not an independently reported fund total. Never use it for validation.
    db.conn.execute("DELETE FROM periodic_shares WHERE source='reference_etf_radar_report'")
    db.conn.execute("DELETE FROM holders WHERE source='reference_etf_radar'")
    db.upsert_holders(holder_rows)

    for item in radar_by_code.values():
        report_date = str(item.get("report_date") or "")
        if item["code"] in codes and is_quarter_end(report_date):
            _check_report_ratio(db, item["code"], report_date)

    share_comparison = _compare_latest_shares(flow, radar, latest_date)
    db.add_check(
        None, latest_date, "cross_project_same_date_shares",
        not share_comparison["large_conflicts"], share_comparison,
    )
    holder_comparison = _compare_national_holders(
        data.get("national_holders", []), holder_rows,
        ignored_codes=set(radar_by_code) - set(verified_radar),
    )
    db.add_check(
        None, "2025-12-31", "cross_project_national_holders",
        not holder_comparison["mismatches"] and not holder_comparison["unmatched"],
        holder_comparison,
    )
    if invalid_reports:
        db.add_check(None, None, "excluded_invalid_report_dates", False, {
            "records": invalid_reports,
            "note": "非季度末日期不是基金定期报告期末，未写入持有人表",
        })
    db.conn.commit()
    return {
        "etfs": len(codes),
        "flow_shares": len(share_rows),
        "radar_shares": len(radar_share_rows),
        "periodic_shares": 0,
        "derived_report_shares_excluded": derived_report_shares_excluded,
        "holders": len(holder_rows),
        "reference_screen_only": sorted(set(radar_by_code) - set(verified_radar)),
        "invalid_reports": invalid_reports,
        "share_comparison": share_comparison,
        "holder_comparison": holder_comparison,
    }


def _compare_latest_shares(flow: dict, radar: dict, latest_date: str | None) -> dict:
    if not latest_date:
        return {"compared": 0, "exact": 0, "large_conflicts": []}
    compact_date = latest_date.replace("-", "")
    compared = 0
    exact = 0
    differences = []
    large = []
    tolerance = 100
    for item in radar["etfs"]:
        code = item["code"]
        rows = flow["shares"].get(code) or []
        match = next((value for day, value in reversed(rows) if day == latest_date), None)
        if match is None:
            continue
        radar_shares = parse_number(item.get("total_share"))
        flow_shares = parse_number(match)
        if radar_shares is None or flow_shares is None:
            continue
        difference = radar_shares - flow_shares
        compared += 1
        exact += abs(difference) < 0.01
        differences.append(abs(difference))
        if abs(difference) > tolerance:
            large.append({"code": code, "difference": difference})
    return {
        "date": latest_date,
        "compared": compared,
        "exact": exact,
        "tolerance_shares": tolerance,
        "max_abs_difference": max(differences) if differences else None,
        "large_conflicts": large,
        "note": "两个第三方项目同日快照；100份仅用于识别异常大差异，不替代交易所逐份核验",
    }


def _compare_national_holders(
    national: list[dict], radar_rows: list[dict], ignored_codes: set[str]
) -> dict:
    indexed: dict[tuple[str, str], dict] = {}
    for row in radar_rows:
        indexed[(row["code"], row["holder_name"].strip())] = row
        group = row["group"]
        if group:
            indexed[(row["code"], f"group:{group}")] = row
    compared = 0
    mismatches = []
    unmatched = []
    for raw in national:
        code = raw["ts_code"][:6]
        name = raw["holder_name"].strip()
        group = normalize_holder(name)
        row = indexed.get((code, name)) or (indexed.get((code, f"group:{group}")) if group else None)
        if row is None:
            if code in ignored_codes:
                continue
            unmatched.append({"code": code, "holder_name": name})
            continue
        amount = parse_number(raw.get("hold_amount"))
        ratio = parse_number(raw.get("hold_ratio"))
        amount_diff = abs(row["hold_amount"] - amount) if amount is not None else None
        ratio_diff = abs(row["hold_ratio"] - ratio) if ratio is not None else None
        compared += 1
        if amount_diff is None or amount_diff > 0.01 or ratio_diff is None or ratio_diff > 0.011:
            mismatches.append({
                "code": code, "holder_name": name,
                "radar_amount": row["hold_amount"], "national_amount": amount,
                "radar_ratio": row["hold_ratio"], "national_ratio": ratio,
                "amount_difference": amount_diff, "ratio_difference": ratio_diff,
            })
    return {
        "compared": compared,
        "mismatches": mismatches,
        "unmatched": unmatched,
        "note": "第三个项目未提供报告期；按相同ETF和持有人与2025-12-31报告期逐条匹配",
    }
