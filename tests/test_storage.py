import tempfile
import unittest
from pathlib import Path

from etf_watch.core import SharePoint
from etf_watch.storage import Database, build_dashboard


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "watch.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_share_upsert_is_idempotent_and_keeps_source(self):
        row = SharePoint("510300", "2026-12-15", 100, source_value="0.01", source_unit="万份")
        self.db.upsert_shares([row])
        changed = SharePoint("510300", "2026-12-15", 101, source_value="0.0101", source_unit="万份")
        self.db.upsert_shares([changed])
        count = self.db.one("SELECT COUNT(*) FROM shares")
        self.assertEqual(count, (1,))
        value = self.db.one("SELECT shares, source FROM shares")
        self.assertEqual(value, (101, "sse"))

    def test_holders_keep_full_top_ten_and_report_dates(self):
        rows = [
            {"code": "510300", "report_date": "2026-06-30", "rank": 1,
             "holder_name": "中央汇金资产管理有限责任公司", "hold_amount": 100,
             "hold_ratio": 42.62, "group": "汇金资管", "source": "sina"},
            {"code": "510300", "report_date": "2026-06-30", "rank": 2,
             "holder_name": "其他持有人", "hold_amount": 20,
             "hold_ratio": 1.2, "group": "", "source": "sina"},
        ]
        self.db.upsert_holders(rows)
        self.db.upsert_holders(rows)
        self.assertEqual(self.db.one("SELECT COUNT(*) FROM holders"), (2,))
        actual = self.db.one(
            "SELECT holder_name, hold_amount FROM holders WHERE holder_name LIKE '%汇金%'"
        )
        self.assertEqual(actual, ("中央汇金资产管理有限责任公司", 100))

    def test_reopening_database_preserves_raw_ratio_and_primary_key(self):
        self.db.upsert_holders([{
            "code": "588180", "report_date": "2025-12-31", "rank": 1,
            "holder_name": "交通银行股份有限公司", "hold_amount": 496_236_000,
            "hold_ratio": 23.0, "raw_ratio": 0.23,
            "group": "", "source": "sina",
        }])
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.assertEqual(self.db.one(
            "SELECT hold_ratio,raw_ratio FROM holders WHERE code='588180'"
        ), (23.0, 0.23))
        primary_key = [
            row[1] for row in self.db.conn.execute("PRAGMA table_info(holders)")
            if row[5]
        ]
        self.assertEqual(primary_key, ["code", "report_date", "holder_name", "source"])

    def test_dashboard_merges_exact_cross_source_holder_aliases(self):
        self.db.upsert_universe([{
            "code": "510300", "name": "沪深300ETF", "exchange": "SSE",
            "index_name": "沪深300", "list_type": "broad_proxy",
        }])
        base = {
            "code": "510300", "report_date": "2025-12-31", "rank": 1,
            "hold_amount": 100, "hold_ratio": 40, "group": "中央汇金",
        }
        self.db.upsert_holders([
            {**base, "holder_name": "中央汇金投资有限责任公司", "source": "sina"},
            {**base, "holder_name": "中央汇金投资有限责任公司", "source": "reference_etf_radar"},
            {**base, "holder_name": "中央汇金", "source": "legacy"},
        ])
        data = build_dashboard(self.db)
        holders = data["etfs"][0]["disclosed_holders"]
        self.assertEqual(len(holders), 1)
        self.assertEqual(holders[0]["holder_name"], "中央汇金投资有限责任公司")
        self.assertIn("中央汇金", holders[0]["aliases"])
        self.assertEqual(set(holders[0]["sources"]), {"sina", "reference_etf_radar", "legacy"})
        self.assertEqual(self.db.one("SELECT COUNT(*) FROM holders"), (3,))

    def test_dashboard_does_not_equate_proxy_pool_with_disclosed_holdings(self):
        self.db.upsert_universe([
            {"code": "510300", "name": "沪深300ETF", "exchange": "SSE",
             "index_name": "沪深300", "list_type": "broad_proxy"},
            {"code": "159919", "name": "沪深300ETF", "exchange": "SZSE",
             "index_name": "沪深300", "list_type": "broad_proxy"},
        ])
        self.db.upsert_shares([
            SharePoint("510300", "2026-12-15", 100),
            SharePoint("159919", "2026-12-14", 40, source="szse"),
            SharePoint("159919", "2026-12-15", 50, source="szse"),
        ])
        self.db.upsert_navs([
            {"code": "159919", "date": "2026-12-15", "nav": 4.0},
        ])
        data = build_dashboard(self.db)
        self.assertEqual(data["meta"]["disclosure_scope"], "top_ten_visible_only")
        self.assertEqual(data["summary"]["latest_share_date"], "2026-12-15")
        self.assertEqual(data["summary"]["total_shares"], 150)
        self.assertIsNone(data["summary"]["share_delta"])
        self.assertEqual(data["summary"]["share_delta_covered"], 1)
        self.assertEqual(data["summary"]["share_delta_total"], 2)
        self.assertIsNone(data["summary"]["net_amount"])
        self.assertEqual(data["summary"]["net_amount_covered"], 1)
        self.assertEqual(len(data["etfs"]), 2)
        self.assertFalse(data["summary"].get("disclosed_national_team_value"))
        self.assertEqual(data["quality"]["missing_nav"], 0)


if __name__ == "__main__":
    unittest.main()
