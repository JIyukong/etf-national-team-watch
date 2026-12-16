import tempfile
import unittest
from pathlib import Path

from etf_watch.collector import (
    _check_report_ratio,
    fetch_szse_history,
    parse_nav_trend,
    parse_periodic_shares,
    parse_report_dates,
    reconcile_exchange_reference_shares,
    sync_szse_pages,
)
from etf_watch.core import SharePoint
from etf_watch.storage import Database


class CollectorTests(unittest.TestCase):
    def test_report_dates_from_selector(self):
        html = '''<select id="tc_slt"><option value="2026-06-30">2026-06-30</option>
        <option value="2025-12-31">2025-12-31</option>
        <option value="2026-01-05">2026-01-05</option></select>'''
        self.assertEqual(parse_report_dates(html), ["2026-06-30", "2025-12-31"])

    def test_nav_timestamps_become_china_dates(self):
        js = 'var Data_netWorthTrend = [{"x":1781712000000,"y":4.123,"equityReturn":0.1}];'
        rows = parse_nav_trend(js, "510300")
        self.assertEqual(rows, [{"code": "510300", "date": "2026-06-18", "nav": 4.123,
                                 "source": "eastmoney"}])

    def test_szse_all_pages_are_combined(self):
        def fetch(page):
            data = [{"fund_code": "159919", "size_date": f"2026-12-1{page}",
                     "current_size": "100"}]
            return [{"metadata": {"pagecount": 2}, "data": data}]

        rows = fetch_szse_history(fetch, "159919")
        self.assertEqual(len(rows), 2)
        self.assertEqual([x.trade_date for x in rows], ["2026-12-11", "2026-12-12"])

    def test_periodic_shares_use_named_column_and_skip_missing_values(self):
        html = """<table><tr><th>截止日期</th><th>期间申购（亿份）</th>
        <th>期末总份额（亿份）</th></tr>
        <tr><td>2026-09-30</td><td>201.07</td><td>241.20</td></tr>
        <tr><td>2026-06-30</td><td>---</td><td>---</td></tr></table>"""
        rows = parse_periodic_shares(html, "510300")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["report_date"], "2026-09-30")
        self.assertEqual(rows[0]["shares"], 24_120_000_000)
        self.assertEqual(rows[0]["source_value"], "241.20")

    def test_periodic_shares_accept_current_date_header(self):
        html = """<table><tr><th class='first'>日期</th><th>期间申购（亿份）</th>
        <th>期间赎回（亿份）</th><th>期末总份额（亿份）</th></tr>
        <tr><td>2026-09-30</td><td>201.07</td><td>149.02</td><td>241.20</td></tr>
        <tr><td>2026-09-20</td><td>0</td><td>0</td><td>999.99</td></tr></table>"""
        rows = parse_periodic_shares(html, "510300")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["report_date"], "2026-09-30")
        self.assertEqual(rows[0]["shares"], 24_120_000_000)

    def test_exchange_reference_reconciliation_allows_szse_rounding(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "watch.db")
            db.upsert_shares([
                SharePoint("159919", "2026-12-15", 21_292_416_600, source="szse"),
                SharePoint("159919", "2026-12-15", 21_292_416_676,
                           source="reference_flow_cache"),
                SharePoint("510300", "2026-12-15", 40_000_000_000, source="sse"),
                SharePoint("510300", "2026-12-15", 40_000_000_000,
                           source="reference_flow_cache"),
            ])
            result = reconcile_exchange_reference_shares(db)
            self.assertEqual(result["compared"], 2)
            self.assertEqual(result["exact"], 1)
            self.assertEqual(result["mismatches"], [])
            self.assertEqual(result["by_source"]["szse"]["within_100"], 1)
            db.close()

    def test_holder_ratio_requires_same_report_date_total(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "watch.db")
            holder = {
                "code": "510300", "report_date": "2025-12-31", "rank": 1,
                "holder_name": "中央汇金投资有限责任公司",
                "hold_amount": 4_000_000_000, "hold_ratio": 40,
                "group": "中央汇金", "source": "sina",
            }
            db.upsert_holders([holder])
            db.upsert_shares([
                SharePoint("510300", "2025-12-30", 9_000_000_000)
            ])
            _check_report_ratio(db, "510300", "2025-12-31")
            row = db.one("SELECT valid, details FROM checks WHERE check_type='holder_ratio'")
            self.assertIsNone(row[0])
            self.assertIn("same_report_date_total_required", row[1])
            db.upsert_periodic_shares([{
                "code": "510300", "report_date": "2025-12-31",
                "shares": 10_000_000_000, "source": "eastmoney_periodic",
                "source_value": "100.00",
            }])
            _check_report_ratio(db, "510300", "2025-12-31")
            row = db.one("SELECT valid, details FROM checks WHERE id=(SELECT MAX(id) FROM checks)")
            self.assertEqual(row[0], 1)
            db.close()

    def test_sina_fraction_ratios_are_normalized_as_a_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "watch.db")
            total = 2_205_000_000
            rows = [
                ("交通银行股份有限公司", 496_236_000, 0.23),
                ("中国工商银行股份有限公司", 495_980_000, 0.22),
                ("中国农业银行股份有限公司", 495_000_000, 0.22),
                ("其他持有人甲", 20_000_000, 0.009),
                ("其他持有人乙", 10_000_000, 0.004),
            ]
            db.upsert_holders([{
                "code": "588180", "report_date": "2025-12-31", "rank": index,
                "holder_name": name, "hold_amount": amount, "hold_ratio": ratio,
                "group": "", "source": "sina",
            } for index, (name, amount, ratio) in enumerate(rows, 1)])
            db.upsert_periodic_shares([{
                "code": "588180", "report_date": "2025-12-31", "shares": total,
                "source": "eastmoney_periodic", "source_value": "22.05",
            }])
            _check_report_ratio(db, "588180", "2025-12-31")
            stored = db.one(
                "SELECT hold_ratio, raw_ratio FROM holders WHERE holder_name=?",
                ("交通银行股份有限公司",),
            )
            self.assertEqual(stored, (23.0, 0.23))
            latest = db.rows(
                "SELECT valid, details FROM checks WHERE id > "
                "(SELECT MAX(id) - 5 FROM checks) ORDER BY id"
            )
            self.assertTrue(all(row["valid"] == 1 for row in latest))
            self.assertIn("fraction_scaled_to_percent", latest[0]["details"])

            _check_report_ratio(db, "588180", "2025-12-31")
            self.assertEqual(db.one(
                "SELECT hold_ratio, raw_ratio FROM holders WHERE holder_name=?",
                ("交通银行股份有限公司",),
            ), (23.0, 0.23))

            # A caller updating only the normalized percentage must not erase
            # the original source ratio.
            db.upsert_holders([{
                "code": "588180", "report_date": "2025-12-31", "rank": 1,
                "holder_name": "交通银行股份有限公司",
                "hold_amount": 496_236_000, "hold_ratio": 23.0,
                "group": "", "source": "sina",
            }])
            _check_report_ratio(db, "588180", "2025-12-31")
            self.assertEqual(db.one(
                "SELECT hold_ratio, raw_ratio FROM holders WHERE holder_name=?",
                ("交通银行股份有限公司",),
            ), (23.0, 0.23))
            db.close()

    def test_szse_failed_second_page_does_not_write_partial_history(self):
        tmp = tempfile.TemporaryDirectory()
        db = Database(Path(tmp.name) / "watch.db")
        calls = 0

        def fetch(page):
            nonlocal calls
            calls += 1
            if page == 2:
                raise TimeoutError("second page failed")
            return [{"metadata": {"pagecount": 2}, "data": [
                {"fund_code": "159919", "size_date": "2026-12-15", "current_size": "100"}
            ]}]

        with self.assertRaises(TimeoutError):
            sync_szse_pages(db, fetch, "159919")
        self.assertEqual(db.one("SELECT COUNT(*) FROM shares"), (0,))
        db.close()
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
