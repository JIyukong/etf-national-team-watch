import tempfile
import unittest
from pathlib import Path

from etf_watch.core import is_quarter_end
from etf_watch.reference import import_reference
from etf_watch.storage import Database


class ReferenceImportTests(unittest.TestCase):
    def test_period_end_validation(self):
        self.assertTrue(is_quarter_end("2025-12-31"))
        self.assertTrue(is_quarter_end("2025-06-30"))
        self.assertFalse(is_quarter_end("2026-01-05"))
        self.assertFalse(is_quarter_end("2025-12-15"))

    def test_complete_holders_are_kept_and_false_positive_is_screen_only(self):
        snapshot = {
            "flow": {
                "names": {"510300": "沪深300ETF"},
                "exchanges": {"510300": "SSE"},
                "indexes": {"510300": "沪深300"},
                "shares": {"510300": [["2025-12-31", 10_000_000_000]]},
            },
            "radar": {
                "trade_date": "2026-12-15",
                "etfs": [
                    {
                        "code": "510300", "name": "300ETF", "exchange": "sh",
                        "report_date": "2025-12-31", "total_share": 9_000_000_000,
                        "report_share": 10_000_000_000,
                        "all_holders": [
                            {"rank": 1, "name": "中央汇金投资有限责任公司",
                             "amount": 4_000_000_000, "ratio": 40},
                            {"rank": 2, "name": "某普通机构",
                             "amount": 100_000_000, "ratio": 1},
                        ],
                    },
                    {
                        "code": "159143", "name": "误命中示例", "exchange": "sz",
                        "report_date": "2026-01-05", "total_share": 1_000_000_000,
                        "all_holders": [
                            {"rank": 1, "name": "深圳证金投资管理有限公司-私募产品",
                             "amount": 100, "ratio": 0.01},
                        ],
                    },
                ],
            },
            "national_holders": [
                {"ts_code": "510300.SH", "holder_name": "中央汇金投资有限责任公司",
                 "hold_amount": "4000000000", "hold_ratio": "40"},
                {"ts_code": "159143.SZ", "holder_name": "深圳证金投资管理有限公司-私募产品",
                 "hold_amount": "100", "hold_ratio": "0.01"},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "watch.db")
            result = import_reference(db, snapshot)
            self.assertEqual(result["holders"], 2)
            self.assertEqual(result["periodic_shares"], 0)
            self.assertEqual(result["derived_report_shares_excluded"], 1)
            self.assertEqual(db.one("SELECT COUNT(*) FROM periodic_shares")[0], 0)
            rows = db.rows(
                "SELECT holder_name, rank, holder_group FROM holders WHERE code='510300' ORDER BY rank"
            )
            self.assertEqual([row["rank"] for row in rows], [1, 2])
            self.assertEqual(rows[1]["holder_name"], "某普通机构")
            self.assertEqual(rows[1]["holder_group"], "")
            self.assertEqual(
                db.one("SELECT COUNT(*) FROM holders WHERE code='159143'")[0], 0
            )
            self.assertEqual(result["holder_comparison"]["compared"], 1)
            self.assertEqual(result["holder_comparison"]["unmatched"], [])
            self.assertEqual(result["holder_comparison"]["mismatches"], [])
            self.assertIn("159143", result["reference_screen_only"])
            db.close()


if __name__ == "__main__":
    unittest.main()
