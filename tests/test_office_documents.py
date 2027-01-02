import tempfile
import unittest
import zipfile
from pathlib import Path

from nexus import doctext


class OfficeDocumentExtractionTests(unittest.TestCase):
    def make_archive(self, name, files):
        path = Path(self.temp.name) / name
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for filename, content in files.items():
                archive.writestr(filename, content)
        return str(path)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp.cleanup()

    def test_docx_text_is_extracted(self):
        path = self.make_archive("sample.docx", {
            "word/document.xml": '<w:document xmlns:w="w"><w:body><w:p><w:r><w:t>Project plan</w:t></w:r></w:p><w:p><w:r><w:t>Second paragraph</w:t></w:r></w:p></w:body></w:document>'
        })
        status, text = doctext.extract(path, ".docx")
        self.assertEqual(status, "ok")
        self.assertIn("Project plan", text)
        self.assertIn("Second paragraph", text)

    def test_pptx_slides_are_extracted_in_numeric_order(self):
        path = self.make_archive("slides.pptx", {
            "ppt/slides/slide2.xml": '<p:sld xmlns:p="p" xmlns:a="a"><a:p><a:r><a:t>Second slide</a:t></a:r></a:p></p:sld>',
            "ppt/slides/slide1.xml": '<p:sld xmlns:p="p" xmlns:a="a"><a:p><a:r><a:t>First slide</a:t></a:r></a:p></p:sld>',
        })
        status, text = doctext.extract(path, ".pptx")
        self.assertEqual(status, "ok")
        self.assertLess(text.index("First slide"), text.index("Second slide"))

    def test_xlsx_shared_and_inline_strings_are_extracted(self):
        path = self.make_archive("sheet.xlsx", {
            "xl/sharedStrings.xml": '<sst xmlns="x"><si><t>Shared workbook</t></si></sst>',
            "xl/worksheets/sheet1.xml": '<worksheet xmlns="x"><sheetData><row><c t="s"><v>0</v></c><c t="inlineStr"><is><t>Inline cell</t></is></c></row></sheetData></worksheet>',
        })
        status, text = doctext.extract(path, ".xlsx")
        self.assertEqual(status, "ok")
        self.assertIn("Shared workbook", text)
        self.assertIn("Inline cell", text)

    def test_open_document_paragraphs_are_extracted(self):
        path = self.make_archive("note.odt", {
            "content.xml": '<office:document-content xmlns:office="o" xmlns:text="t"><office:body><text:p>Open document text</text:p><text:h>Heading content</text:h></office:body></office:document-content>'
        })
        status, text = doctext.extract(path, ".odt")
        self.assertEqual(status, "ok")
        self.assertIn("Open document text", text)
        self.assertIn("Heading content", text)

    def test_oversized_compressed_office_archive_is_rejected(self):
        path = self.make_archive("unsafe.docx", {
            "word/document.xml": "A" * 100000
        })
        status, text = doctext.extract(path, ".docx")
        self.assertEqual(status, "error")
        self.assertEqual(text, "")


if __name__ == "__main__":
    unittest.main()
