import os
import tempfile
import unittest

from openpyxl import load_workbook, Workbook
from PIL import Image

from excel_report import (create_excel_report, _put_photo,
                           _PHOTO_COL_MAX_WIDTH_CM, PX_PER_CM)


class SignatureStampTests(unittest.TestCase):
    """서명 그림은 '(인)' 도장 글자 위에 겹쳐 찍혀야 한다 (인장을 대신하는 게 아니라)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _build(self, signature_path):
        out = os.path.join(self.tmp.name, 'report.xlsx')
        create_excel_report(
            '2026-08', '샘플상사A', [{'name': '품목1'}], out,
            inspector_name='홍길동', signature_path=signature_path)
        return load_workbook(out)

    def test_stamp_text_is_always_present_even_with_signature(self):
        sig_path = os.path.join(self.tmp.name, 'signature.png')
        Image.new('RGBA', (60, 30), (0, 0, 0, 0)).save(sig_path, format='PNG')

        wb = self._build(sig_path)
        ws = wb.active

        stamp_cells = [c for row in ws.iter_rows() for c in row if c.value == '(인)']
        self.assertTrue(stamp_cells, "서명 그림이 있어도 '(인)' 글자가 남아 있어야 한다")
        self.assertTrue(len(ws._images) >= 1, '서명 그림이 시트에 올라가야 한다')

    def test_stamp_text_present_without_signature(self):
        wb = self._build(None)
        ws = wb.active
        stamp_cells = [c for row in ws.iter_rows() for c in row if c.value == '(인)']
        self.assertTrue(stamp_cells)
        self.assertEqual(len(ws._images), 0)


class PhotoSizeTests(unittest.TestCase):
    """가로로 긴 사진이 '사진' 열 밖으로 튀어나오면 안 된다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_wide_photo_is_capped_to_column_width(self):
        # openpyxl은 워크북을 다시 읽으면 이미지 크기를 파일 원본 픽셀로
        # 되돌려 버려서(표시 크기가 아니라) 저장 직전 객체를 직접 확인한다.
        # 실제 엑셀에서 보이는 크기는 여기서 정한 width/height(앵커의 ext)를
        # 그대로 따른다.
        photo_path = os.path.join(self.tmp.name, 'wide.jpg')
        # 아주 가로로 긴 사진(파노라마) — 세로만 맞추면 옆 칸까지 삐져나온다
        Image.new('RGB', (2000, 200), 'gray').save(photo_path, format='JPEG')

        ws = Workbook().active
        _put_photo(ws, 1, photo_path)

        self.assertEqual(len(ws._images), 1)
        max_px = _PHOTO_COL_MAX_WIDTH_CM * PX_PER_CM
        self.assertLessEqual(ws._images[0].width, max_px + 1)
        self.assertGreater(ws._images[0].width, 0)


if __name__ == '__main__':
    unittest.main()
