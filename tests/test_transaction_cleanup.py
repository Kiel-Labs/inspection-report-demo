"""품목을 다 지운 입고 건은 사이드바에 0원짜리로 남지 않고 함께 지워져야 한다.

실제로 품목을 하나씩 지우다가 입고 건에 품목이 하나도 안 남았는데도
날짜별 목록에 "0원"으로 그대로 남아 있다는 지적을 받아 고쳤다.
"""
import os
import tempfile
import unittest

import database as db


class TransactionCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data_dir = db._DATA_DIR
        db._DATA_DIR = self.temp.name
        os.makedirs(os.path.join(self.temp.name, "photos"), exist_ok=True)
        os.makedirs(os.path.join(self.temp.name, db.UPDATE_DIRNAME), exist_ok=True)
        db.init_db()

    def tearDown(self):
        db.close_connection()
        db._DATA_DIR = self.old_data_dir
        self.temp.cleanup()

    def test_deleting_the_last_item_removes_the_now_empty_transaction(self):
        txn_id = db.create_transaction("2026-08-14", "샘플상사A", month="2026-08")
        item_id = db.add_item(txn_id, date="2026-08-14", name="필터",
                               purchaser="김도윤", packing="EA",
                               quantity=1, unit_price=10000)

        db.delete_item(item_id)

        remaining = db.get_supplier_transactions("2026-08", "샘플상사A")
        self.assertEqual(remaining, [],
                          "품목이 하나도 안 남은 입고 건은 목록에서도 사라져야 합니다")

    def test_transaction_survives_while_it_still_has_items(self):
        txn_id = db.create_transaction("2026-08-14", "샘플상사A", month="2026-08")
        first = db.add_item(txn_id, date="2026-08-14", name="필터",
                             purchaser="김도윤", packing="EA",
                             quantity=1, unit_price=10000)
        db.add_item(txn_id, date="2026-08-14", name="비커",
                    purchaser="김도윤", packing="EA",
                    quantity=2, unit_price=5000)

        db.delete_item(first)

        remaining = db.get_supplier_transactions("2026-08", "샘플상사A")
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["total_amount"], 11000)


if __name__ == "__main__":
    unittest.main()
