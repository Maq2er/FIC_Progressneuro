import os
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from fic import extract
from fic.models import ExtractionError
from fic.rapid import Rapid

MODELS = os.environ.get("FIC_RAPID_MODELS")
FONT = os.environ.get("FIC_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")

class TestRapid(unittest.TestCase):
    def test_missing_models_fails_before_backend_initialization(self):
        with tempfile.TemporaryDirectory() as directory:
            backend=Rapid(directory)
            with self.assertRaisesRegex(ExtractionError,"Missing RapidOCR model"):
                backend.read(Image.new("RGB",(20,20)),1)

    @unittest.skipUnless(MODELS,"Set FIC_RAPID_MODELS for actual optional model integration test")
    def test_real_cyrillic_clean_and_rotated_twelve_degrees(self):
        text=("ТРЕБОВАНИЯ К ПАРТИИ\nСклад № 7. Отчёт за декабрь 2026 г.\n"
              "Получено 128 единиц, остаток 43 единицы.\nМаркировка: АБ-204, температура +16 °С.\n"
              "Сумма: 12 345,67 руб. Проверено 31.12.2026.\nПередача следующей смене после сверки.")
        image=Image.new("RGB",(1800,900),"white")
        ImageDraw.Draw(image).multiline_text((100,100),text,font=ImageFont.truetype(FONT,48),fill="black",spacing=23)
        backend=Rapid(MODELS)
        with tempfile.TemporaryDirectory() as directory:
            for name,img in [("clean",image),("skew12",image.rotate(12,Image.Resampling.BICUBIC,expand=True,fillcolor="white"))]:
                file=Path(directory)/(name+".png")
                img.save(file)
                page=extract(file,backend=backend).pages[0]
                self.assertIn("ТРЕБОВАНИЯ К ПАРТИИ",page.text)
                self.assertIn("128 единиц",page.text)
                self.assertGreater(len(page.blocks),3)
                self.assertEqual(page.ocr_engine,backend.name)
                self.assertTrue(all(b.bbox and b.source==backend.name for b in page.blocks))
