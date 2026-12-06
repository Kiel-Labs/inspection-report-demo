"""화면(HTML)과 화면 코드(app.js)가 서로 맞는지 확인한다.

설정에서 항목을 뺄 때 app.js에 남은 `$('u-open')` 같은 참조를 지우지 않으면
그 줄에서 예외가 나면서 그 뒤 이벤트 연결이 통째로 끊긴다(버튼이 아무것도
안 눌리는 그 증상). 실제로 겪었던 실수라 여기서 막는다.
"""
import os
import re
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class UiWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "ui", "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(ROOT, "ui", "app.js"), encoding="utf-8") as f:
            cls.js = f.read()
        with open(os.path.join(ROOT, "ui", "style.css"), encoding="utf-8") as f:
            cls.css = f.read()

        # index.html에 있는 id + app.js가 직접 만들어 넣는 id
        cls.ids = set(re.findall(r'id="([\w-]+)"', cls.html))
        cls.ids |= set(re.findall(r'id="([\w-]+)"', cls.js))

    def test_every_element_app_js_looks_up_exists(self):
        missing = sorted({
            name for name in re.findall(r"\$\('([\w-]+)'\)", self.js)
            if name not in self.ids
        })
        self.assertEqual(
            missing, [],
            f"app.js가 찾는 요소가 화면에 없습니다: {missing} — "
            "화면에서 지웠다면 app.js의 참조도 함께 지워야 합니다.")

    def test_item_table_columns_match_rendered_cells(self):
        """헤더/행의 칸 수와 CSS 열 정의 수가 어긋나면 표가 밀린다."""
        # 기본(좁은 창) 규칙: 공급가액을 숨기므로 열이 하나 적다
        base = re.search(
            r"\.item-head, \.item-row \{\s*grid-template-columns:([^;]+);", self.css)
        self.assertIsNotNone(base, "기본 grid-template-columns 규칙을 찾지 못했습니다")
        base_cols = len(re.findall(r"\S+px|minmax\([^)]*\)|1fr", base.group(1)))

        wide = re.search(
            r"@media \(min-width: 1140px\).*?grid-template-columns:([^;]+);",
            self.css, re.S)
        self.assertIsNotNone(wide, "넓은 창용 grid-template-columns 규칙을 찾지 못했습니다")
        wide_cols = len(re.findall(r"\S+px|minmax\([^)]*\)|1fr", wide.group(1)))

        self.assertEqual(wide_cols, base_cols + 1,
                         "넓은 창에서는 공급가액 열 하나만 더 있어야 합니다")

    def test_supply_column_is_hidable(self):
        """공급가액은 좁은 창에서 숨기므로 전용 클래스가 있어야 한다."""
        self.assertIn('col-supply', self.js)
        self.assertIn('.col-supply { display: none; }', self.css)


if __name__ == "__main__":
    unittest.main()
