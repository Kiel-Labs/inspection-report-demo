import os
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

import database as db


class LocalMirrorTests(unittest.TestCase):
    """공유 저장소가 끊겨도 마지막 스냅샷을 조회할 수 있어야 한다."""

    def setUp(self):
        db._wait_for_mirror(5)
        db.close_connection()
        self.old_data_dir = db._DATA_DIR
        self.old_fallback = db._FALLBACK_REASON
        self.old_local_dir = db._local_default_dir
        self.old_network_check = db._is_network_storage
        self.shared = tempfile.TemporaryDirectory()
        self.local = tempfile.TemporaryDirectory()
        db._local_default_dir = lambda: self.local.name
        db._is_network_storage = lambda path: path == self.shared.name
        db._DATA_DIR = self.shared.name
        db._FALLBACK_REASON = None
        os.makedirs(os.path.join(self.shared.name, 'photos'), exist_ok=True)

    def tearDown(self):
        db._wait_for_mirror(5)
        db.close_connection()
        db._DATA_DIR = self.old_data_dir
        db._FALLBACK_REASON = self.old_fallback
        db._local_default_dir = self.old_local_dir
        db._is_network_storage = self.old_network_check
        self.shared.cleanup()
        self.local.cleanup()

    def test_shared_commit_is_mirrored_and_read_falls_back_when_disconnected(self):
        db.init_db()
        txn_id = db.create_transaction('2026-09-04', '테스트업체', month='2026-09')
        db.add_item(txn_id, date='2026-09-04', name='미러 품목', quantity=2,
                    unit='EA', unit_price=5000)
        self.assertTrue(db._wait_for_mirror(5))

        mirror_db = os.path.join(self.local.name, 'inspection.db')
        self.assertTrue(os.path.isfile(mirror_db))
        conn = sqlite3.connect(mirror_db)
        try:
            self.assertEqual(
                conn.execute("SELECT name FROM items").fetchone()[0], '미러 품목')
        finally:
            conn.close()

        # 열린 공유 연결이 갑자기 끊긴 상황을 재현한다. 읽기 요청은 같은
        # 호출 안에서 로컬 미러로 재시도되어 사용자가 목록을 볼 수 있다.
        shared_conn = db.get_connection()
        shared_conn._real.close()
        self.assertEqual(db.get_months(), ['2026-09'])
        self.assertEqual(db._DATA_DIR, self.local.name)
        self.assertIn('최신 미러', db._FALLBACK_REASON)

    def test_commit_during_sync_queues_one_final_snapshot(self):
        first_started = threading.Event()
        release_first = threading.Event()
        calls = []

        def slow_sync(_path=None):
            calls.append(len(calls) + 1)
            if len(calls) == 1:
                first_started.set()
                release_first.wait(3)
            return True

        with mock.patch.object(db, '_sync_shared_to_local', side_effect=slow_sync):
            db._schedule_mirror_sync()
            self.assertTrue(first_started.wait(2))
            db._schedule_mirror_sync()
            release_first.set()
            self.assertTrue(db._wait_for_mirror(5))

        self.assertEqual(calls, [1, 2])


if __name__ == '__main__':
    unittest.main()
