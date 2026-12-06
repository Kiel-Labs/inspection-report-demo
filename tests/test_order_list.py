import os
import sqlite3
import tempfile
import unittest

import database as db
import excel_paste
import app
from app import Api

# app.py는 로딩창이 뜬 뒤에야 무거운 모듈을 불러온다(app._load_backend 참고).
# 테스트에는 로딩창이 없으므로 여기서 한 번 직접 불러온다.
app._load_backend(lambda *a, **k: None)


IMAGE_HEADER = (
    "입고일자\t요청일자\t거래처\t구매팀\t구매자\t품목\t분류\t수량\t단위\t"
    "단가\t공급가액\t부가세액\t총액"
)


class OrderListParserTests(unittest.TestCase):
    def test_image_format_reads_buyer_and_uses_unit_as_packing(self):
        text = "\n".join([
            "샘플상사A 8월 발주 품목",
            IMAGE_HEADER,
            "2026-08-14\t2026-06-27\t샘플상사A\t예시연구팀\t홍길동\t"
            "Overhead Stirrer\t실험\t1\tEA\t540,000\t540,000\t54,000\t594,000",
            "\t\t\t\t\t\t\t\t\t\t540,000\t54,000\t594,000",
        ])

        result = excel_paste.parse(text)

        self.assertIsNone(result["error"])
        self.assertEqual(result["kind"], "order_list")
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual(item["supplier"], "샘플상사A")
        self.assertEqual(item["purchaser"], "홍길동")
        self.assertEqual(item["packing"], "EA")
        self.assertEqual(item["unit_price"], 540000)
        self.assertEqual(result["groups"][0]["supply"], 540000)
        self.assertEqual(result["groups"][0]["total"], 594000)

    def test_chemical_format_accepts_purchase_vendor_and_decimal_packing(self):
        header = (
            "입고일자\t요청일자\t구매처\t용도\t구매팀\t구매자\t품목\tCASNo\tP/N\t"
            "Maker\tPacking\t단위\t수량\t비고\t단가\t공급가액\t부가세액\t총액"
        )
        row = (
            "2026-08-11\t2026-08-10\t가상화학C\t연구\t예시연구팀\t이샘플\t"
            "Acetone (ELH) 99.8%\t67-64-1\t1009-8568\tDAEJUNG\t3.8\tL\t2\t\t"
            "22,000\t44,000\t4,400\t48,400"
        )

        item = excel_paste.parse(f"{header}\n{row}")["items"][0]

        self.assertEqual(item["supplier"], "가상화학C")
        self.assertEqual(item["purchaser"], "이샘플")
        self.assertEqual(item["name"], "Acetone (ELH) 99.8%")
        self.assertEqual(item["packing"], "3.8L")
        self.assertEqual(item["quantity"], 2)

    def test_missing_buyer_and_price_columns_are_left_blank(self):
        header = "입고일자\t거래처\t품목\t수량"
        result = excel_paste.parse(f"{header}\n2026-08-14\t샘플상사A\tFlask\t2")

        self.assertIsNone(result["error"])
        item = result["items"][0]
        self.assertEqual(item["purchaser"], "")
        self.assertEqual(item["unit_price"], 0)

    def test_orderer_and_amount_columns_fill_buyer_and_price(self):
        header = "입고일자\t거래처\t주문자\t품목\t수량\t금액"
        row = "2026-08-14\t샘플상사A\t홍길동\tFlask\t2\t10,000"

        item = excel_paste.parse(f"{header}\n{row}")["items"][0]

        self.assertEqual(item["purchaser"], "홍길동")
        self.assertEqual(item["unit_price"], 5000)

    def test_old_partial_order_sheet_is_rejected(self):
        result = excel_paste.parse("품목\tPacking\t수량\nAcetone\t1L\t2")
        self.assertIn("필수 열", result["error"])


class OrderListIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.old_data_dir = db._DATA_DIR
        db.close_connection()
        self.temp = tempfile.TemporaryDirectory()
        db._DATA_DIR = self.temp.name
        os.makedirs(os.path.join(self.temp.name, "photos"), exist_ok=True)
        os.makedirs(os.path.join(self.temp.name, db.UPDATE_DIRNAME), exist_ok=True)
        db.init_db()
        self.api = Api()

    def tearDown(self):
        db.close_connection()
        db._DATA_DIR = self.old_data_dir
        self.temp.cleanup()

    def test_import_stores_buyer_and_matches_only_current_report_month(self):
        old_txn = db.create_transaction("2026-07-31", "샘플상사A", month="2026-07")
        db.add_item(old_txn, date="2026-07-31", name="실험실 3구 수전",
                    purchaser="이전 구매자", packing="EA", quantity=1,
                    unit_price=128000)
        text = "\n".join([
            IMAGE_HEADER,
            "2026-08-14\t2026-06-18\t샘플상사A\t예시연구팀\t김예시\t"
            "실험실 3구 수전\t실험\t1\tEA\t128,000\t128,000\t12,800\t140,800",
        ])

        preview = self.api.preview_order_list(text)
        self.assertEqual(preview["month"], "2026-08")
        self.assertEqual(preview["add"], 1)
        self.assertEqual(preview["update"], 0)

        imported = self.api.import_order_list(text)
        self.assertTrue(imported["ok"])
        rows = db.get_month_items("2026-08", "샘플상사A")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["purchaser"], "김예시")
        self.assertEqual(rows[0]["packing"], "EA")

        second = self.api.preview_order_list(text)
        self.assertEqual(second["same"], 1)
        self.assertEqual(second["add"], 0)
        repeated = self.api.import_order_list(text)
        self.assertTrue(repeated["ok"])
        self.assertEqual(repeated["same"], 1)
        self.assertEqual(len(db.get_month_items("2026-08", "샘플상사A")), 1)

    def test_one_paste_lands_in_a_single_closing_month(self):
        """한 번에 붙여넣은 표는 날짜가 여러 달에 걸쳐 있어도 전부 한 달
        (가장 늦은 날짜의 마감월)로 들어가야 한다 — 표 하나는 한 번의
        마감에 대응한다는 요청으로 정했다.

        (예전엔 각 건을 자기 날짜의 달로 따로 쪼갰었다 — 월 구분 규칙이
        뒤집힌 두 번째 사례다. database.py "월 구분 규칙" 주석 참고.)
        """
        text = "\n".join([
            IMAGE_HEADER,
            "2026-07-28\t2026-06-01\t샘플상사A\t예시연구팀\t김예시\t"
            "필터\t실험\t2\tEA\t10,000\t20,000\t2,000\t22,000",
            "2026-08-01\t2026-06-01\t샘플상사A\t예시연구팀\t김예시\t"
            "비커\t실험\t1\tEA\t5,000\t5,000\t500\t5,500",
        ])

        result = self.api.import_order_list(text)
        self.assertTrue(result["ok"])
        self.assertEqual(result["month"], "2026-08")
        self.assertEqual(len(db.get_month_items("2026-08", "샘플상사A")), 2)
        self.assertEqual(len(db.get_month_items("2026-07", "샘플상사A")), 0)

    def test_25th_onward_counts_as_next_months_closing(self):
        """직전달 25일부터 들어온 물건은 다음 달 마감으로 본다
        (예: 7월 28일 입고 물건은 8월 마감에 들어간다)."""
        def month_for(date):
            text = "\n".join([
                IMAGE_HEADER,
                f"{date}\t2026-06-01\t샘플상사A\t예시연구팀\t김예시\t"
                "필터\t실험\t2\tEA\t10,000\t20,000\t2,000\t22,000",
            ])
            return self.api.preview_order_list(text)["month"]

        self.assertEqual(month_for("2026-07-24"), "2026-07")
        self.assertEqual(month_for("2026-07-25"), "2026-08")
        self.assertEqual(month_for("2026-12-25"), "2027-01")

    def test_old_database_is_migrated_with_purchaser_column(self):
        db.close_connection()
        db_path = os.path.join(self.temp.name, "inspection.db")
        os.remove(db_path)
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, transaction_id INTEGER)")
        conn.commit()
        conn.close()

        db.init_db()
        columns = {row["name"] for row in db.get_connection().execute(
            "PRAGMA table_info(items)").fetchall()}
        self.assertIn("purchaser", columns)


if __name__ == "__main__":
    unittest.main()
