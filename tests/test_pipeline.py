import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
from docx import Document as Word
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from fic import extract, Options, Limits, ExtractionError
from fic.ocr import parse_tsv

FONT = os.environ.get("FIC_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
TESSDATA = os.environ.get("FIC_TEST_TESSDATA")
LANG = os.environ.get("FIC_TEST_LANG", "rus+eng")

def sample_image(text, size=(1600, 340), font_size=54):
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    draw.multiline_text((60, 55), text, font=ImageFont.truetype(FONT, font_size), fill="black", spacing=20)
    return img

class TestExtraction(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.opt = Options(language=LANG, tessdata_dir=TESSDATA, psm=6)

    def test_txt_preserves_content(self):
        file = self.root / "sample.txt"
        text = "Заголовок\n\nTotal: 42\nСтрока.\n"
        file.write_text(text, encoding="utf-8")
        with patch("fic.ocr.shutil.which", side_effect=AssertionError("Native text must not access OCR")):
            doc = extract(file)
        self.assertEqual(doc.pages[0].text, text)
        self.assertEqual(len(doc.pages[0].blocks), 2)
        self.assertIsNone(doc.pages[0].number)

    def test_html_ignores_scripts_and_external_resources(self):
        file = self.root / "sample.html"
        file.write_text('<html><head><title>hidden</title></head><body><h1>Заголовок</h1><p>Hello &amp; world</p><script>hidden</script><img src="https://invalid.invalid/pixel"><table><tr><td>12</td><td>34</td></tr></table></body></html>', encoding="utf-8")
        text = extract(file).pages[0].text
        self.assertIn("Заголовок", text)
        self.assertIn("Hello & world", text)
        self.assertIn("12\t34", text)
        self.assertNotIn("hidden", text)
        blocks = extract(file).pages[0].blocks
        self.assertEqual(blocks[0].kind, "heading")
        self.assertEqual(blocks[-1].kind, "table_row")

    def test_docx_preserves_heading_table_and_order(self):
        file = self.root / "sample.docx"
        word = Word()
        word.add_heading("Документ", level=1)
        table = word.add_table(rows=2, cols=2)
        table.cell(0,0).text = "Наименование"
        table.cell(0,1).text = "Количество"
        table.cell(1,0).text = "Бумага"
        table.cell(1,1).text = "12"
        word.add_paragraph("Конец")
        word.save(file)
        result = extract(file).pages[0]
        self.assertEqual([b.kind for b in result.blocks], ["heading", "table", "paragraph"])
        self.assertEqual(result.blocks[1].rows, [["Наименование","Количество"], ["Бумага","12"]])
        self.assertLess(result.text.index("Документ"), result.text.index("Бумага"))
        self.assertLess(result.text.index("Бумага"), result.text.index("Конец"))

    def test_archive_limit(self):
        file = self.root / "fake.docx"
        with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("fake.xml", "X" * 10000)
        with self.assertRaisesRegex(ExtractionError, "uncompressed"):
            extract(file, Options(limits=Limits(max_archive_bytes=100)))

    def test_input_limits(self):
        file = self.root / "sample.txt"
        file.write_text("abc")
        for limits, message in [(Limits(max_file_bytes=1), "file-size"), (Limits(max_text_chars=2), "text limit")]:
            with self.assertRaisesRegex(ExtractionError, message):
                extract(file, Options(limits=limits))
        with self.assertRaisesRegex(ExtractionError, "existing"):
            extract(self.root / "missing.pdf")
        file = self.root / "bad.pdf"
        file.write_bytes(b"not PDF")
        with self.assertRaisesRegex(ExtractionError, "invalid"):
            extract(file)
        file = self.root / "huge.png"
        Image.new("RGB", (20, 20)).save(file)
        with self.assertRaisesRegex(ExtractionError, "pixel limit"):
            extract(file, Options(limits=Limits(max_pixels=399)))

    def test_native_pdf_without_tesseract(self):
        file = self.root / "native.pdf"
        pdf = canvas.Canvas(str(file))
        pdf.drawString(40, 750, "Native PDF text page 1")
        pdf.showPage()
        pdf.drawString(40, 750, "Native PDF text page 2")
        pdf.save()
        with patch("fic.ocr.shutil.which", side_effect=AssertionError("Native PDF must not access OCR")):
            doc = extract(file)
        self.assertEqual([p.source for p in doc.pages], ["pdf_native", "pdf_native"])
        self.assertIn("page 2", doc.pages[1].text)
        self.assertEqual(doc.pages[1].blocks[0].page, 2)
        with self.assertRaisesRegex(ExtractionError, "page limit"):
            extract(file, Options(limits=Limits(max_pages=1)))

    def test_real_ocr_png_jpeg(self):
        for suffix in ("png", "jpg"):
            file = self.root / ("test." + suffix)
            sample_image("Проверка OCR\nInvoice 2026").save(file)
            result = extract(file, self.opt).pages[0]
            self.assertIn("Проверка", result.text) if "rus" in LANG else None
            self.assertIn("Invoice", result.text)
            self.assertEqual(result.source, "ocr")
            self.assertTrue(result.blocks)
            self.assertTrue(all(b.bbox and b.page == 1 for b in result.blocks))

    def test_default_osd_handles_rotated_page(self):
        text = ("Test report 2026\nMonthly operations report.\n"
                "Reviewed 45 records with no errors.\nDelivery date: 15 January.\n"
                "Result: documents accepted.")
        image = sample_image(text, size=(1700,900), font_size=48)
        file = self.root / "rotated.png"
        image.transpose(Image.Transpose.ROTATE_90).save(file)
        page = extract(file, Options(language=LANG, tessdata_dir=TESSDATA)).pages[0]
        self.assertIn("Monthly operations report.", page.text)
        self.assertIn("Delivery date: 15 January.", page.text)

    def test_backend_contract_and_total_pixel_budget(self):
        file = self.root / "test.png"
        Image.new("RGB", (20, 20)).save(file)
        class TestBackend:
            def read(self, image, page):
                from fic.models import Block
                return "Alternate backend", [Block("p1:test:1", page, "ocr_line", "test", "Alternate backend")], list(image.size)
        doc = extract(file, backend=TestBackend())
        self.assertEqual(doc.pages[0].text, "Alternate backend")
        with self.assertRaisesRegex(ExtractionError, "total pixel budget"):
            extract(file, Options(limits=Limits(max_total_pixels=399)), backend=TestBackend())

    def test_real_mixed_pdf(self):
        file = self.root / "mixed.pdf"
        image = sample_image("Проверка PDF\nScan page 42")
        pdf = canvas.Canvas(str(file), pagesize=(600, 800))
        pdf.drawString(30, 750, "Native page")
        pdf.showPage()
        pdf.drawImage(ImageReader(image), 30, 500, width=540, height=115)
        pdf.showPage()
        pdf.drawString(30, 750, "Native caption")
        pdf.drawImage(ImageReader(sample_image("Проверка PDF\nScan page 42", size=(1600, 1200))), 30, 220, width=540, height=405)
        pdf.save()
        doc = extract(file, self.opt)
        self.assertEqual([p.source for p in doc.pages], ["pdf_native", "ocr", "pdf_hybrid"])
        self.assertIn("Scan page 42", doc.pages[1].text)
        self.assertIn("Native caption", doc.pages[2].text)
        self.assertIn("Scan page 42", doc.pages[2].ocr_supplement)
        self.assertTrue(all(b.page == 3 for b in doc.pages[2].blocks))
        self.assertIn("supplemental OCR", doc.as_text())

    def test_language_missing_explained(self):
        file = self.root / "test.png"
        sample_image("OCR").save(file)
        with self.assertRaisesRegex(ExtractionError, "Missing OCR language pack"):
            extract(file, Options(language="nonexistent_123", tessdata_dir=TESSDATA))

    def test_tsv_parser(self):
        tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        tsv += "5\t1\t1\t1\t1\t1\t10\t20\t30\t10\t80\tHello\n"
        tsv += "5\t1\t1\t1\t1\t2\t45\t19\t30\t12\t90\tworld\n"
        block = parse_tsv(tsv, 3)[0]
        self.assertEqual((block.text, block.bbox, block.confidence, block.page), ("Hello world", [10,19,75,31], 85, 3))

    def test_cli_json_and_safe_output(self):
        src = self.root / "sample.txt"
        dest = self.root / "data.json"
        src.write_text("Пример", encoding="utf-8")
        command = [sys.executable, "-m", "fic", str(src), "-o", str(dest)]
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.assertEqual(json.loads(dest.read_text())["pages"][0]["text"], "Пример")
        failure = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(failure.returncode, 2)
        self.assertIn("already exists", failure.stderr)

if __name__ == "__main__":
    unittest.main()
