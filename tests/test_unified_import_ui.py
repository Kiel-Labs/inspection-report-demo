import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class UnifiedImportUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "ui", "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(ROOT, "ui", "app.js"), encoding="utf-8") as f:
            cls.js = f.read()

    def test_header_has_one_unified_import_entry(self):
        self.assertIn('id="btn-import-data"', self.html)
        self.assertNotIn('id="btn-order-list"', self.html)
        self.assertNotIn('id="btn-import"', self.html)

    def test_import_dialog_accepts_table_and_pdf(self):
        for element_id in ("import-text", "import-preview", "import-pdf-zone",
                           "import-pdf-select", "import-save"):
            self.assertIn(f'id="{element_id}"', self.html)

    def test_both_existing_import_flows_are_reused(self):
        self.assertIn("api().preview_order_list(text)", self.js)
        self.assertIn("api().import_order_list(text, keepDuplicates)", self.js)
        self.assertIn("api().import_pdf(null)", self.js)
        self.assertIn("api().import_pdf_data(payload)", self.js)


if __name__ == "__main__":
    unittest.main()
