"""엑셀/워드 작성 모듈은 시작 시간을 줄이려고 내보내기 순간에만 불러온다
(app._ensure_report_writers). 그 지연 로딩 배선이 실제로 맞물리는지 확인한다.
"""
import io
import os
import tempfile
import unittest

from PIL import Image

import app
import database as db

app._load_backend(lambda *a, **k: None)


def _tiny_png():
    buf = io.BytesIO()
    Image.new('RGB', (4, 4), 'white').save(buf, format='PNG')
    return buf.getvalue()


class _FakeWindow:
    """create_file_dialog만 흉내 내는 가짜 창"""

    def __init__(self, path):
        self._path = path

    def create_file_dialog(self, *a, **k):
        return self._path


class ExportLazyImportTests(unittest.TestCase):
    def setUp(self):
        self.old_data_dir = db._DATA_DIR
        db.close_connection()
        self.temp = tempfile.TemporaryDirectory()
        db._DATA_DIR = self.temp.name
        os.makedirs(os.path.join(self.temp.name, 'photos'), exist_ok=True)
        os.makedirs(os.path.join(self.temp.name, db.UPDATE_DIRNAME), exist_ok=True)
        db.init_db()

        # 매 테스트마다 새로 불러오는지까지 보려면 지워 둔다
        app.create_excel_report = None
        app.excel_filename = None
        app.create_inspection_report = None

    def tearDown(self):
        db.close_connection()
        db._DATA_DIR = self.old_data_dir
        self.temp.cleanup()

    def test_export_word_loads_writers_lazily_and_creates_file(self):
        self.assertIsNone(app.create_excel_report, '아직 내보내기 전이니 불려 있으면 안 된다')

        txn = db.create_transaction('2026-08-11', '샘플상사A', month='2026-08')
        item_id = db.add_item(txn, date='2026-08-11', name='품목1', packing='EA',
                               quantity=1, unit_price=1000)
        # 사진 없는 품목은 기본으로 내보내기에서 빠지므로 하나 붙여 둔다
        db.add_photo_bytes(item_id, _tiny_png(), '.png')

        out_path = os.path.join(self.temp.name, 'out.xlsx')
        api = app.Api()
        api._window = _FakeWindow(out_path)

        res = api.export_word('2026-08', '샘플상사A')

        self.assertIsNotNone(app.create_excel_report, '내보낸 뒤에는 불려 있어야 한다')
        self.assertTrue(res['ok'], res.get('error'))
        self.assertTrue(os.path.exists(out_path))


if __name__ == '__main__':
    unittest.main()
