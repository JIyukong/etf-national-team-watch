from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

WAN = 10_000


def is_quarter_end(value: str) -> bool:
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return False
    return (parsed.month, parsed.day) in {(3, 31), (6, 30), (9, 30), (12, 31)}


@dataclass(frozen=True)
class SharePoint:
    code: str
    trade_date: str
    shares: float
    name: str = ""
    source: str = "sse"
    source_value: str = ""
    source_unit: str = "份"


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("，", "")
    if not text or text in {"-", "--", "---", "—", "——", "None", "null"}:
        return None
    try:
        number = float(text.rstrip("%"))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _pages(payload: dict, expected_pages: int | None) -> tuple[int, int]:
    info = payload.get("pageHelp") or {}
    total = int(parse_number(info.get("pageCount")) or 1)
    if expected_pages is None:
        return total, 1
    if expected_pages < total:
        raise ValueError(
            f"incomplete SSE response: received {expected_pages}/{total} pages"
        )
    return total, expected_pages


def parse_sse_payload(
    payload: dict, trade_date: str, expected_pages: int | None = None
) -> list[SharePoint]:
    _pages(payload, expected_pages)
    result = payload.get("result")
    if result is None:
        raise ValueError("SSE response has no result list")
    rows = []
    for item in result:
        raw = item.get("TOT_VOL")
        value = parse_number(raw)
        code = str(item.get("SEC_CODE", "")).strip().zfill(6)
        row_date = str(item.get("STAT_DATE") or trade_date)[:10]
        if value is None:
            raise ValueError(f"invalid SSE TOT_VOL for {code}: {raw!r}")
        if not re.fullmatch(r"\d{6}", code) or value < 0 or row_date != trade_date:
            raise ValueError(f"invalid SSE row: {code}, {raw!r}, {row_date!r}")
        rows.append(SharePoint(
            code=code,
            trade_date=row_date,
            shares=value * WAN,
            name=str(item.get("SEC_NAME") or "").strip(),
            source="sse",
            source_value=str(raw),
            source_unit="万份",
        ))
    return rows


def parse_szse_payload(
    payload: list[dict], expected_pages: int = 1
) -> tuple[list[SharePoint], bool]:
    if not payload:
        raise ValueError("SZSE response has no report block")
    block = payload[0]
    metadata = block.get("metadata") or {}
    total = int(parse_number(metadata.get("pagecount")) or 1)
    if expected_pages < total:
        return [], False
    rows = []
    for item in block.get("data") or []:
        raw = item.get("current_size")
        value = parse_number(raw)
        code = str(item.get("fund_code") or item.get("txtDm") or "").strip().zfill(6)
        trade_date = str(item.get("size_date") or "")[:10]
        if value is None or not trade_date:
            raise ValueError(f"invalid SZSE row for {code}: {raw!r}, {trade_date!r}")
        rows.append(SharePoint(
            code=code,
            trade_date=trade_date,
            shares=value * WAN,
            name=str(item.get("security_short_name") or item.get("fund_name") or "").strip(),
            source="szse",
            source_value=str(raw),
            source_unit="万份",
        ))
    return rows, True


def parse_sina_holders(payload: dict, code: str, report_date: str) -> list[dict]:
    try:
        data = payload["result"]["data"]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"invalid Sina holder response for {code}") from exc
    if data is None:
        return []
    rows = []
    for rank, item in enumerate(data, 1):
        raw_amount = item.get("cyfe")
        raw_ratio = item.get("zfeb")
        amount = parse_number(raw_amount)
        ratio = parse_number(raw_ratio)
        name = str(item.get("cyrmc") or "").strip()
        if not name or amount is None or ratio is None:
            raise ValueError(f"invalid Sina holder row for {code}: {item!r}")
        rows.append({
            "code": code,
            "report_date": report_date,
            "rank": rank,
            "holder_name": name,
            "hold_amount": amount,
            "hold_ratio": ratio,
            "raw_ratio": ratio,
            "group": normalize_holder(name),
            "source": "sina",
        })
    return rows


def normalize_holder(name: str) -> str:
    if "中央汇金投资" in name or name.strip() == "中央汇金":
        return "中央汇金"
    if "汇金资产管理" in name or "汇金资管" in name:
        return "汇金资管"
    if "中国证券金融" in name or name.strip() == "证金公司":
        return "证金公司"
    if re.search(r"全国社保基金|全国社会保障基金", name):
        return "社保基金"
    if re.search(r"基本养老保险基金", name):
        return "养老基金"
    if "梧桐树投资平台" in name or "凤山投资" in name or "坤藤投资" in name:
        return "外管局"
    return ""


def classify_holder(name: str) -> bool:
    return bool(normalize_holder(name))


def validate_holder_ratio(
    amount: float, ratio_percent: float, total_shares: float | None,
    total_share_rounding: float = 0, ratio_rounding: float | None = None,
) -> dict:
    if not total_shares or total_shares <= 0:
        return {"valid": None, "deviation": None, "reason": "missing_total_shares"}
    implied = amount / total_shares * 100
    # By default zfeb is a percentage rounded to two decimals. Some reports
    # expose hundredths of a fraction instead, requiring a wider tolerance.
    if ratio_rounding is None:
        disclosed_ratio_tolerance = max(0.021, abs(ratio_percent) * 0.001)
    else:
        disclosed_ratio_tolerance = max(ratio_rounding, abs(ratio_percent) * 0.001)
    share_precision_tolerance = 0.0
    if total_share_rounding:
        lower_total = max(total_shares - total_share_rounding, 1)
        upper_total = total_shares + total_share_rounding
        lower_implied = amount / lower_total * 100
        upper_implied = amount / upper_total * 100
        share_precision_tolerance = max(
            abs(lower_implied - implied), abs(upper_implied - implied)
        )
    tolerance = disclosed_ratio_tolerance + share_precision_tolerance
    deviation = implied - ratio_percent
    valid = abs(deviation) <= tolerance
    return {
        "valid": valid,
        "deviation": deviation,
        "implied_ratio": implied,
        "tolerance": tolerance,
        "ratio_rounding_tolerance": disclosed_ratio_tolerance,
        "share_precision_tolerance": share_precision_tolerance,
        "reason": "ok" if valid else "ratio_mismatch",
    }


def _latest_nav(navs: dict[str, float], on_or_before: str) -> tuple[str | None, float | None]:
    dates = sorted(d for d in navs if d <= on_or_before)
    if not dates:
        return None, None
    selected = dates[-1]
    value = navs[selected]
    if value is None or value <= 0:
        raise ValueError(f"invalid NAV on {selected}: {value}")
    return selected, value


def change_summary(
    series: list[SharePoint], navs: dict[str, float], target_date: str
) -> dict:
    ordered = sorted((p for p in series if p.trade_date <= target_date), key=lambda p: p.trade_date)
    current = ordered[-1]
    previous = ordered[-2] if len(ordered) >= 2 else None
    nav_date, nav = _latest_nav(navs, current.trade_date)
    if previous is None:
        return {
            "code": current.code,
            "date": current.trade_date,
            "shares": current.shares,
            "share_delta": None,
            "previous_date": None,
            "net_amount": None,
            "nav": nav,
            "nav_date": nav_date,
            "multi_day": None,
            "suspected_corporate_action": False,
            "quality": "no_previous_share_date",
        }

    share_delta = current.shares - previous.shares
    net_amount = share_delta * nav if nav is not None else None
    missing = nav is None
    stale_nav = bool(nav_date and nav_date < current.trade_date)
    ratio = current.shares / previous.shares if previous.shares > 0 else None
    suspected = bool(ratio is not None and (ratio >= 1.3 or ratio <= 0.7))
    quality = "ok"
    if missing:
        quality = "missing_nav"
    elif stale_nav:
        quality = "stale_nav_estimated"
    if suspected:
        quality += "+suspected_corporate_action"
    start = date.fromisoformat(previous.trade_date)
    end = date.fromisoformat(current.trade_date)
    weekdays = sum(
        1 for offset in range(1, (end - start).days + 1)
        if date.fromordinal(start.toordinal() + offset).weekday() < 5
    )
    return {
        "code": current.code,
        "date": current.trade_date,
        "shares": current.shares,
        "previous_shares": previous.shares,
        "share_delta": share_delta,
        "previous_date": previous.trade_date,
        "net_amount": net_amount,
        "nav": nav,
        "nav_date": nav_date,
        "multi_day": weekdays > 1,
        "calendar_days": (end - start).days,
        "suspected_corporate_action": suspected,
        "quality": quality,
    }
