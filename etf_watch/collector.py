from __future__ import annotations

import html as html_lib
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .core import (
    is_quarter_end,
    parse_number,
    parse_sina_holders,
    parse_sse_payload,
    parse_szse_payload,
    validate_holder_ratio,
)
from .storage import Database
from .universe import TARGETS

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36"
SSE_URL = "https://query.sse.com.cn/commonQuery.do"
SZSE_URL = "https://fund.szse.cn/api/report/ShowReport/data"
SINA_HOLDERS = "https://stock.finance.sina.com.cn/fundInfo/api/openapi.php/CaihuiFundInfoService.getFundHolder"
SINA_REPORTS = "https://stock.finance.sina.com.cn/fundInfo/view/FundInfo_JJCYR.php"
NAV_URL = "https://fund.eastmoney.com/pingzhongdata/{code}.js"


class Http:
    def __init__(self, timeout=30, retries=3, pause=0.15):
        self.timeout = timeout
        self.retries = retries
        self.pause = pause

    def get(self, url: str, referer: str, encoding="utf-8") -> str:
        last_error = None
        for attempt in range(self.retries):
            try:
                request = urllib.request.Request(url, headers={
                    "User-Agent": USER_AGENT,
                    "Referer": referer,
                    "Accept": "application/json,text/plain,*/*",
                })
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = response.read()
                if not body.strip():
                    raise ValueError("empty response body")
                time.sleep(self.pause)
                return body.decode(encoding, errors="replace")
            except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                last_error = exc
                if attempt + 1 < self.retries:
                    time.sleep(1.5 * (attempt + 1) + random.random())
        raise RuntimeError(f"GET failed after {self.retries} attempts: {url}: {last_error}")

    def json(self, url: str, referer: str, encoding="utf-8"):
        text = self.get(url, referer, encoding)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON from {url}: {text[:160]!r}") from exc


def sse_url(trade_date: str, page: int, page_size: int = 5000) -> str:
    query = {
        "isPagination": "true", "pageHelp.pageSize": str(page_size),
        "pageHelp.pageNo": str(page), "pageHelp.beginPage": str(page),
        "pageHelp.cacheSize": "1", "pageHelp.endPage": str(page),
        "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
        "STAT_DATE": trade_date,
    }
    return SSE_URL + "?" + urllib.parse.urlencode(query)


def fetch_sse_day(http: Http, trade_date: str) -> tuple[list, dict]:
    referer = "https://www.sse.com.cn/"
    first = http.json(sse_url(trade_date, 1), referer)
    info = first.get("pageHelp") or {}
    pages = int(float(str(info.get("pageCount") or 1).replace(",", "")))
    payloads = [first]
    for page in range(2, pages + 1):
        payloads.append(http.json(sse_url(trade_date, page), referer))
    rows = []
    seen = set()
    for index, payload in enumerate(payloads, 1):
        page_info = payload.get("pageHelp") or {}
        page_no = parse_number(page_info.get("pageNo"))
        if page_no is not None and int(page_no) != index:
            raise ValueError(f"SSE page mismatch for {trade_date}: expected {index}, got {page_no}")
        parsed = parse_sse_payload(
            payload, trade_date,
            expected_pages=pages if index == len(payloads) else None,
        )
        for row in parsed:
            if row.code in seen:
                raise ValueError(f"duplicate SSE row for {trade_date} {row.code}")
            seen.add(row.code)
        rows.extend(parsed)
    expected_total = parse_number(info.get("total"))
    if expected_total is not None and int(expected_total) != len(rows):
        raise ValueError(
            f"incomplete SSE rows for {trade_date}: {len(rows)}/{int(expected_total)}"
        )
    return rows, {"pages": pages, "total": info.get("total"), "rows": len(rows)}


def szse_url(code: str, start: str, end: str, page: int) -> str:
    query = {
        "SHOWTYPE": "JSON", "CATALOGID": "fund_jjgm", "TABKEY": "tab1",
        "txtDm": code, "txtStart": start, "txtEnd": end, "PAGENO": str(page),
    }
    return SZSE_URL + "?" + urllib.parse.urlencode(query)


def fetch_szse_history(fetch_page, code: str = "159919", start="2026-01-01", end="2026-12-16") -> list:
    first = fetch_page(1)
    metadata = first[0].get("metadata") or {}
    pages = int(float(str(metadata.get("pagecount") or 1).replace(",", "")))
    payloads = [first]
    for page in range(2, pages + 1):
        payloads.append(fetch_page(page))
    rows = []
    seen = set()
    for index, payload in enumerate(payloads, 1):
        parsed, complete = parse_szse_payload(payload, expected_pages=pages)
        if index == len(payloads) and not complete:
            raise ValueError(f"incomplete SZSE pagination for {code}")
        for row in parsed:
            if row.code != code or not start <= row.trade_date <= end:
                raise ValueError(
                    f"unexpected SZSE row for {code}: {row.code} {row.trade_date}"
                )
            key = (row.code, row.trade_date)
            if key in seen:
                raise ValueError(f"duplicate SZSE row for {code} {row.trade_date}")
            seen.add(key)
        rows.extend(parsed)
    expected_records = parse_number(metadata.get("recordcount"))
    if expected_records is not None and int(expected_records) != len(rows):
        raise ValueError(
            f"incomplete SZSE rows for {code}: {len(rows)}/{int(expected_records)}"
        )
    return rows


def sync_szse_pages(db: Database, fetch_page, code: str, start="2026-01-01", end="2026-12-16"):
    rows = fetch_szse_history(fetch_page, code, start, end)
    target = {x[0] for x in TARGETS}
    rows = [row for row in rows if row.code == code and row.code in target]
    db.upsert_shares(rows)
    return len(rows)


def parse_report_dates(html: str) -> list[str]:
    values = re.findall(r'<option[^>]+value=["\'](\d{4}-\d{2}-\d{2})["\']', html)
    return sorted({x for x in values if is_quarter_end(x)}, reverse=True)


def parse_periodic_shares(html: str, code: str):
    def cells(fragment):
        text = re.sub(r"<[^>]+>", "", fragment)
        return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()

    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.I | re.S)
    header = None
    for row in rows:
        values = [cells(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.I | re.S)]
        if "期末总份额（亿份）" in values and (
            "截止日期" in values or "日期" in values
        ):
            header = values
            break
    if header is None:
        raise ValueError(f"periodic share table header not found for {code}")
    date_column = "截止日期" if "截止日期" in header else "日期"
    date_index = header.index(date_column)
    share_index = header.index("期末总份额（亿份）")
    parsed = []
    for row in rows:
        values = [cells(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.I | re.S)]
        if len(values) <= max(date_index, share_index):
            continue
        report_date = values[date_index]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", report_date):
            continue
        if not is_quarter_end(report_date):
            continue
        raw = values[share_index].replace(",", "")
        value = parse_number(raw)
        if value is None:
            continue
        if value <= 0:
            raise ValueError(f"invalid periodic shares for {code} {report_date}: {raw}")
        parsed.append({
            "code": code,
            "report_date": report_date,
            "shares": value * 100_000_000,
            "source": "eastmoney_periodic",
            "source_value": raw,
        })
    if not parsed:
        raise ValueError(f"no usable periodic share rows for {code}")
    return parsed


def sync_periodic_shares(db: Database, http: Http, codes: list[str]):
    total = 0
    errors = []
    for code in codes:
        url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=gmbd&code={code}"
        try:
            text = http.get(url, f"https://fundf10.eastmoney.com/gmbd_{code}.html")
            rows = parse_periodic_shares(text, code)
            db.upsert_periodic_shares(rows)
            total += len(rows)
        except Exception as exc:
            message = f"periodic shares {code}: {type(exc).__name__}: {exc}"
            print(message)
            errors.append(message)
    return {"rows": total, "errors": errors}


def reconcile_periodic_shares(db: Database):
    compared = 0
    mismatches = []
    periodic = db.rows("SELECT * FROM periodic_shares ORDER BY code, report_date")
    for row in periodic:
        daily_rows = db.rows(
            "SELECT * FROM shares WHERE code=? AND trade_date=?",
            (row["code"], row["report_date"]),
        )
        for daily in daily_rows:
            compared += 1
            difference = daily["shares"] - row["shares"]
            if abs(difference) > 500_001:
                mismatches.append({
                    "code": row["code"],
                    "report_date": row["report_date"],
                    "daily_source": daily["source"],
                    "daily_shares": daily["shares"],
                    "periodic_shares": row["shares"],
                    "difference": difference,
                })
    result = {"compared": compared, "mismatches": mismatches, "tolerance_shares": 500_001}
    db.add_check(
        None, None, "periodic_share_reconciliation", not mismatches, result,
    )
    return result


def reconcile_exchange_reference_shares(db: Database):
    rows = db.rows("""
        SELECT e.code, e.trade_date, e.source AS exchange_source,
               e.shares AS exchange_shares, r.shares AS reference_shares
        FROM shares e
        JOIN shares r ON r.code=e.code AND r.trade_date=e.trade_date
        WHERE e.source IN ('sse', 'szse') AND r.source='reference_flow_cache'
        ORDER BY e.code, e.trade_date
    """)
    mismatches = []
    by_source = {}
    exact = 0
    for row in rows:
        difference = row["exchange_shares"] - row["reference_shares"]
        source = row["exchange_source"]
        stats = by_source.setdefault(source, {"compared": 0, "exact": 0, "within_100": 0})
        stats["compared"] += 1
        stats["exact"] += difference == 0
        stats["within_100"] += abs(difference) <= 100
        exact += difference == 0
        if abs(difference) > 100:
            mismatches.append({**row, "difference": difference})
    result = {
        "compared": len(rows), "exact": exact, "tolerance_shares": 100,
        "tolerance_reason": "SZSE source rounds to 0.01 万份 = 100 shares",
        "by_source": by_source, "mismatches": mismatches,
    }
    db.add_check(None, None, "exchange_reference_share_reconciliation",
                 not mismatches, result)
    return result


def parse_nav_trend(js: str, code: str) -> list[dict]:
    match = re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\])\s*;", js, re.S)
    if not match:
        raise ValueError(f"Data_netWorthTrend not found for {code}")
    data = json.loads(match.group(1))
    rows = []
    for item in data:
        timestamp = int(item["x"]) / 1000
        china_date = datetime.fromtimestamp(timestamp, timezone(timedelta(hours=8))).date().isoformat()
        nav = float(item["y"])
        if nav > 0:
            rows.append({"code": code, "date": china_date, "nav": nav, "source": "eastmoney"})
    return rows


def sync_navs(db: Database, http: Http, codes: list[str], since: str | None = None):
    total = 0
    errors = []
    for code in codes:
        url = NAV_URL.format(code=code)
        try:
            js = http.get(url, f"https://fund.eastmoney.com/{code}.html")
            rows = parse_nav_trend(js, code)
            if since:
                rows = [row for row in rows if row["date"] >= since]
            if not rows:
                raise ValueError("no NAV rows in requested range")
            db.upsert_navs(rows)
            total += len(rows)
        except Exception as exc:
            message = f"NAV {code}: {type(exc).__name__}: {exc}"
            print(message)
            errors.append(message)
    return {"rows": total, "errors": errors}


def sync_holders(db: Database, http: Http, codes: list[str], periods=2):
    total = 0
    errors = []
    for code in codes:
        referer = f"{SINA_REPORTS}?symbol={code}"
        try:
            html = http.get(referer, "https://finance.sina.com.cn/", encoding="gb18030")
            reports = parse_report_dates(html)[:periods]
            if not reports:
                raise ValueError("no report periods found")
            for report_date in reports:
                query = urllib.parse.urlencode({"symbol": code, "date": report_date})
                payload = http.json(SINA_HOLDERS + "?" + query, referer)
                rows = parse_sina_holders(payload, code, report_date)
                db.upsert_holders(rows)
                total += len(rows)
                _check_report_ratio(db, code, report_date)
        except Exception as exc:
            message = f"holders {code}: {type(exc).__name__}: {exc}"
            print(message)
            errors.append(message)
    return {"rows": total, "errors": errors}


def _normalize_sina_ratios(db: Database, code: str, report_date: str, total_shares: float):
    rows = db.rows("""
        SELECT * FROM holders
        WHERE code=? AND report_date=? AND source='sina' ORDER BY rank
    """, (code, report_date))
    if len(rows) < 3:
        return {}
    scores = {}
    for mode, scale in (("percent", 1), ("fraction", 100)):
        valid = 0
        for row in rows:
            raw = row["raw_ratio"] if row["raw_ratio"] is not None else row["hold_ratio"]
            result = validate_holder_ratio(
                row["hold_amount"], raw * scale, total_shares,
                total_share_rounding=500_000,
                ratio_rounding=0.5 if scale == 100 else None,
            )
            valid += bool(result["valid"])
        scores[mode] = valid
    required = max(2, (len(rows) * 3 + 4) // 5)
    use_fraction = (
        scores["fraction"] >= required
        and scores["fraction"] > scores["percent"] * 2
    )
    scale = 100 if use_fraction else 1
    for row in rows:
        raw = row["raw_ratio"] if row["raw_ratio"] is not None else row["hold_ratio"]
        db.conn.execute(
            "UPDATE holders SET hold_ratio=?, raw_ratio=? WHERE code=? AND report_date=? "
            "AND holder_name=? AND source='sina'",
            (raw * scale, raw, code, report_date, row["holder_name"]),
        )
    db.conn.commit()
    return {
        "mode": "fraction_scaled_to_percent" if use_fraction else "percent",
        "scale": scale,
        "candidate_valid": scores,
        "raw_ratio_preserved": True,
    }


def _check_report_ratio(db: Database, code: str, report_date: str):
    holder_rows = db.rows(
        "SELECT * FROM holders WHERE code=? AND report_date=? ORDER BY rank",
        (code, report_date),
    )
    candidates = db.rows("""
        SELECT report_date AS trade_date, shares, source FROM periodic_shares
        WHERE code=? AND report_date=? AND source='eastmoney_periodic' LIMIT 1
    """, (code, report_date))
    if not candidates:
        for row in holder_rows:
            db.add_check(code, report_date, "holder_ratio", None, {
                "holder": row["holder_name"],
                "reason": "same_report_date_total_required"})
        return
    total_shares = candidates[0]["shares"]
    ratio_modes = {"sina": _normalize_sina_ratios(db, code, report_date, total_shares)}
    holder_rows = db.rows(
        "SELECT * FROM holders WHERE code=? AND report_date=? ORDER BY rank",
        (code, report_date),
    )
    share_date = candidates[0]["trade_date"]
    share_source = candidates[0]["source"]
    for row in holder_rows:
        mode = ratio_modes.get(row["source"], {})
        result = validate_holder_ratio(
            row["hold_amount"], row["hold_ratio"], total_shares,
            total_share_rounding=500_000,
            ratio_rounding=0.5 if mode.get("scale") == 100 else None,
        )
        result.update({"holder": row["holder_name"], "share_date": share_date,
                       "share_source": share_source,
                       "ratio_mode": mode.get("mode"),
                       "raw_ratio": row["raw_ratio"],
                       "note": "同一报告期总份额；占比和总份额按披露精度计入双方舍入误差，原始占比保留在 raw_ratio"})
        db.add_check(code, report_date, "holder_ratio", result["valid"], result)


def daterange(start: str, end: str):
    current = date.fromisoformat(start)
    last = date.fromisoformat(end)
    while current <= last:
        yield current.isoformat()
        current += timedelta(days=1)


def latest_completed_periods(today: date | None = None) -> list[str]:
    today = today or datetime.now(timezone(timedelta(hours=8))).date()
    year = today.year
    candidates = [f"{year}-06-30", f"{year - 1}-12-31", f"{year - 1}-06-30", f"{year - 2}-12-31"]
    return [x for x in candidates if x <= today.isoformat()][:2]


def verify_live_sample(http: Http, output: Path):
    """Fetch independent public snapshots for manual/automated same-day comparison."""
    result = {"fetched_at": datetime.now(timezone.utc).isoformat(), "samples": {}}
    for code, exchange in [("510300", "SSE"), ("159919", "SZSE")]:
        if exchange == "SSE":
            end = datetime.now(timezone(timedelta(hours=8))).date()
            for offset in range(10):
                day = (end - timedelta(days=offset)).isoformat()
                rows, _ = fetch_sse_day(http, day)
                selected = [x for x in rows if x.code == code]
                if selected:
                    result["samples"][code] = {"date": day, "rows": [vars(x) for x in selected]}
                    break
        else:
            end = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
            start = (date.fromisoformat(end) - timedelta(days=30)).isoformat()
            def fetch(page):
                return http.json(szse_url(code, start, end, page), "https://fund.szse.cn/")
            rows = fetch_szse_history(fetch, code, start, end)
            selected = [x for x in rows if x.code == code]
            if selected:
                result["samples"][code] = {"date": selected[-1].trade_date,
                                            "rows": [vars(selected[-1])]}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
