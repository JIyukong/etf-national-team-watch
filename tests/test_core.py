import unittest
from datetime import date

from etf_watch.core import (
    SharePoint,
    change_summary,
    classify_holder,
    normalize_holder,
    parse_number,
    parse_sse_payload,
    parse_szse_payload,
    parse_sina_holders,
    validate_holder_ratio,
)


class ParsingTests(unittest.TestCase):
    def test_sse_wan_shares_are_converted_once(self):
        payload = {
            "result": [
                {"SEC_CODE": "510300", "SEC_NAME": "沪深300ETF", "TOT_VOL": "2,500,626.68"}
            ],
            "pageHelp": {"total": 1, "pageCount": 1},
        }
        rows = parse_sse_payload(payload, "2026-12-15")
        self.assertEqual(rows[0].shares, 25_006_266_800)
        self.assertEqual(rows[0].source_value, "2,500,626.68")
        self.assertEqual(rows[0].source_unit, "万份")

    def test_sse_page_without_completion_context_is_parsed(self):
        payload = {"result": [{"SEC_CODE": "510050", "TOT_VOL": "2500626.68"}],
                   "pageHelp": {"total": 944, "pageCount": 189}}
        rows = parse_sse_payload(payload, "2026-12-15")
        self.assertEqual(rows[0].shares, 25_006_266_800)

    def test_sse_rejects_incomplete_pagination(self):
        payload = {"result": [{"SEC_CODE": "510300", "TOT_VOL": "1"}],
                   "pageHelp": {"total": 944, "pageCount": 2}}
        with self.assertRaisesRegex(ValueError, "incomplete"):
            parse_sse_payload(payload, "2026-12-15", expected_pages=1)

    def test_szse_reports_native_wan_shares_and_metadata(self):
        payload = [{
            "metadata": {"pagecount": 1, "recordcount": 1},
            "data": [{"fund_code": "159919", "security_short_name": "沪深300ETF",
                      "size_date": "2026-12-15", "current_size": "2,129,241.66"}],
        }]
        rows, complete = parse_szse_payload(payload, expected_pages=1)
        self.assertTrue(complete)
        self.assertEqual(rows[0].shares, 21_292_416_600)
        self.assertEqual(rows[0].trade_date, "2026-12-15")

    def test_sina_holder_amount_is_already_in_shares(self):
        payload = {"result": {"data": [
            {"cyrmc": "中央汇金资产管理有限责任公司", "cyfe": "37858500000", "zfeb": "42.62"}
        ]}}
        rows = parse_sina_holders(payload, "510300", "2026-06-30")
        self.assertEqual(rows[0]["hold_amount"], 37_858_500_000)
        self.assertEqual(rows[0]["hold_ratio"], 42.62)
        self.assertEqual(rows[0]["raw_ratio"], 42.62)
        self.assertEqual(rows[0]["rank"], 1)
        self.assertEqual(rows[0]["source"], "sina")

    def test_number_parser_rejects_invalid_instead_of_zero(self):
        self.assertEqual(parse_number("1,234.5"), 1234.5)
        self.assertIsNone(parse_number(""))
        self.assertIsNone(parse_number("--"))


class HolderTests(unittest.TestCase):
    def test_only_specific_disclosed_holders_are_classified(self):
        self.assertEqual(normalize_holder("中央汇金投资有限责任公司"), "中央汇金")
        self.assertEqual(normalize_holder("汇金资管"), "汇金资管")
        self.assertEqual(normalize_holder("中国证券金融股份有限公司"), "证金公司")
        self.assertEqual(normalize_holder("全国社保基金一一八组合"), "社保基金")
        self.assertEqual(normalize_holder("基本养老保险基金八零二组合"), "养老基金")
        self.assertEqual(normalize_holder("某社保相关产品"), "")
        self.assertFalse(classify_holder("香港中央结算有限公司"))

    def test_ratio_check_allows_rounding_but_flags_bad_amount(self):
        # 37,858,500,000 / 88,824,xxx,xxx ~= 42.62%; use exact implied shares.
        amount = 37_858_500_000
        total = amount / 0.4262
        result = validate_holder_ratio(amount, 42.62, total)
        self.assertTrue(result["valid"])
        bad = validate_holder_ratio(amount * 10000, 42.62, total)
        self.assertFalse(bad["valid"])

    def test_ratio_check_allows_rounded_periodic_total(self):
        # A 0.01 亿份 total is rounded to the nearest 1,000,000 shares.
        amount = 10_000_000
        result = validate_holder_ratio(
            amount, 12.90, 77_500_000, total_share_rounding=500_000
        )
        self.assertLess(abs(result["deviation"] - 0.006), 0.01)
        self.assertTrue(result["valid"])
        bad = validate_holder_ratio(
            amount * 2, 12.90, 77_500_000, total_share_rounding=500_000
        )
        self.assertFalse(bad["valid"])


class ChangeTests(unittest.TestCase):
    def test_change_uses_previous_available_date_and_labels_gap(self):
        series = [
            SharePoint("510300", "2026-12-11", 100e8),
            SharePoint("510300", "2026-12-15", 110e8),
        ]
        row = change_summary(series, {"2026-12-11": 4.0, "2026-12-15": 4.1}, "2026-12-15")
        self.assertEqual(row["share_delta"], 10e8)
        self.assertEqual(row["previous_date"], "2026-12-11")
        self.assertTrue(row["multi_day"])
        self.assertLess(abs(row["net_amount"] - 41e8), 0.01)
        self.assertEqual(row["nav_date"], "2026-12-15")

    def test_missing_nav_does_not_become_zero_flow(self):
        series = [SharePoint("510300", "2026-12-14", 100), SharePoint("510300", "2026-12-15", 110)]
        row = change_summary(series, {}, "2026-12-15")
        self.assertIsNone(row["net_amount"])
        self.assertEqual(row["quality"], "missing_nav")

    def test_no_change_is_zero_only_with_actual_nav(self):
        series = [SharePoint("510300", "2026-12-14", 100), SharePoint("510300", "2026-12-15", 100)]
        row = change_summary(series, {"2026-12-15": 4.0}, "2026-12-15")
        self.assertEqual(row["net_amount"], 0)

    def test_large_share_jump_is_flagged_not_deleted(self):
        series = [SharePoint("510300", "2026-12-14", 100e8), SharePoint("510300", "2026-12-15", 180e8)]
        row = change_summary(series, {"2026-12-15": 1.0}, "2026-12-15")
        self.assertTrue(row["suspected_corporate_action"])
        self.assertEqual(row["share_delta"], 80e8)
        self.assertIsNotNone(row["net_amount"])


if __name__ == "__main__":
    unittest.main()
