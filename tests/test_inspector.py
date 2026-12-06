import io
import os
import tempfile
import unittest

from PIL import Image

import database as db


class InspectorSharedStorageTests(unittest.TestCase):
    """검수자 이름·서명은 공용 저장소에 저장되어 모든 PC에서 같아야 한다."""

    def setUp(self):
        self.old_data_dir = db._DATA_DIR
        self.old_local_dir = db._local_default_dir
        db.close_connection()
        self.shared = tempfile.TemporaryDirectory()
        self.local = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(self.shared.name, 'photos'), exist_ok=True)
        os.makedirs(os.path.join(self.shared.name, db.UPDATE_DIRNAME), exist_ok=True)
        db._DATA_DIR = self.shared.name
        db._local_default_dir = lambda: self.local.name

    def tearDown(self):
        db.close_connection()
        db._DATA_DIR = self.old_data_dir
        db._local_default_dir = self.old_local_dir
        self.shared.cleanup()
        self.local.cleanup()

    def _make_png(self, path):
        Image.new('RGB', (10, 10), 'white').save(path, format='PNG')

    def test_name_and_signature_are_saved_under_shared_data_dir(self):
        db.set_inspector_name('홍길동')
        src = os.path.join(self.local.name, 'source.png')
        self._make_png(src)
        db.set_signature(src)

        info = db.get_inspector()
        self.assertEqual(info['name'], '홍길동')
        self.assertTrue(info['signature_path'].startswith(self.shared.name))
        self.assertFalse(
            os.path.exists(os.path.join(self.local.name, 'signature.png')))

    def test_signature_background_is_removed_but_ink_stays(self):
        # 흰 종이에 서명한 사진을 흉내낸다: 흰 배경 + 가운데 검은 '잉크'
        img = Image.new('RGB', (40, 40), 'white')
        for x in range(15, 25):
            for y in range(15, 25):
                img.putpixel((x, y), (10, 10, 10))
        src = os.path.join(self.local.name, 'signed.png')
        img.save(src, format='PNG')

        db.set_signature(src)

        saved = Image.open(db.get_inspector()['signature_path']).convert('RGBA')
        self.assertEqual(saved.getpixel((0, 0))[3], 0, '모서리(종이 배경)는 지워져야 한다')
        self.assertGreater(saved.getpixel((20, 20))[3], 0, '가운데 잉크는 남아 있어야 한다')

    def test_signature_can_be_registered_by_pasted_bytes(self):
        # Ctrl+V로 붙여넣은 서명도 파일 선택과 똑같이 공용 저장소에 저장돼야 한다
        buf = io.BytesIO()
        Image.new('RGBA', (20, 10), (0, 0, 0, 0)).save(buf, format='PNG')

        db.set_signature_bytes(buf.getvalue())

        info = db.get_inspector()
        self.assertTrue(info['has_signature'])
        self.assertTrue(info['signature_path'].startswith(self.shared.name))

    def test_old_local_inspector_is_migrated_to_shared_storage(self):
        # 예전 버전처럼 이 PC 로컬 폴더에만 이름·서명이 있던 상황을 흉내낸다
        os.makedirs(self.local.name, exist_ok=True)
        self._make_png(os.path.join(self.local.name, 'signature.png'))
        with open(os.path.join(self.local.name, 'config.json'), 'w', encoding='utf-8') as f:
            f.write('{"inspector_name": "이전 검수자"}')

        db.init_db()

        info = db.get_inspector()
        self.assertEqual(info['name'], '이전 검수자')
        self.assertTrue(os.path.exists(
            os.path.join(self.shared.name, 'signature.png')))


if __name__ == '__main__':
    unittest.main()
