import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image

from fic import Options, ExtractionError
from fic.models import Block
from fic.scan_tool import scan_document, main
from test_pipeline import sample_image, TESSDATA

class ScanToolTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.path = self.dir/'photo.png'
        self.sample = 'ПРОВЕРКА ДОКУМЕНТА\nРегистрация 31.12.2026\nПартия АБ-204, сумма 150 рублей.\nСклад 7, количество 128 единиц.'
        sample_image(self.sample, size=(1700,600), font_size=48).save(self.path)
        self.opt = Options(tessdata_dir=TESSDATA)

    def test_real_scan_png_raster_and_searchable_pdf(self):
        import pypdfium2 as pdfium
        digest = hashlib.sha256(self.path.read_bytes()).digest()
        result = scan_document(self.path, self.opt, engine='tesseract')
        self.assertIn('ПРОВЕРКА', result.document.pages[0].text)
        self.assertEqual(digest, hashlib.sha256(self.path.read_bytes()).digest())
        self.assertTrue(result.png.startswith(b'\x89PNG'))
        self.assertTrue(result.pdf.startswith(b'%PDF'))
        self.assertIsNotNone(result.searchable_pdf)
        self.assertTrue(result.scan['searchable_pdf_available'])
        with pdfium.PdfDocument(result.pdf) as pdf:
            page = pdf[0]; text = page.get_textpage(); self.assertFalse(text.get_text_bounded().strip()); text.close(); page.close()
        with pdfium.PdfDocument(result.searchable_pdf) as pdf:
            page = pdf[0]; text = page.get_textpage(); self.assertIn('ПРОВЕРКА', text.get_text_bounded()); text.close(); page.close()

    def test_empty_primary_falls_back_without_merging(self):
        class Empty:
            name = 'tesseract'; last_pdf = None
            def read(self, image, page): return '', [], list(image.size)
        class Other:
            name = 'rapidocr_ppocrv5_cyrillic'
            def read(self, image, page):
                b=Block('line:1',page,'ocr_line',self.name,'Сумма 150 рублей',[0,0,50,20],93)
                return b.text,[b],list(image.size)
        with patch('fic.scan_tool.OCR',return_value=Empty()), patch('fic.rapid.Rapid',return_value=Other()):
            result=scan_document(self.path,self.opt,engine='auto',models_dir=self.dir,mode='original')
        self.assertEqual(result.document.pages[0].text,'Сумма 150 рублей')
        self.assertEqual(result.review['selected_reason'],'primary_empty')
        self.assertEqual(result.review['primary_text'],'')
        self.assertIsNone(result.searchable_pdf)

    def test_comparison_does_not_change_primary(self):
        class Primary:
            name='tesseract';last_pdf=None
            def read(self,image,page):
                b=Block('a',page,'ocr_line',self.name,'Сумма 150 рублей',[0,0,50,20],99)
                return b.text,[b],list(image.size)
        class Alternate:
            name='rapidocr_ppocrv5_cyrillic'
            def read(self,image,page):
                b=Block('b',page,'ocr_line',self.name,'Сумма 180 рублей',[0,0,50,20],99)
                return b.text,[b],list(image.size)
        with patch('fic.scan_tool.OCR',return_value=Primary()),patch('fic.rapid.Rapid',return_value=Alternate()):
            result=scan_document(self.path,self.opt,engine='compare',models_dir=self.dir,mode='original')
        self.assertEqual(result.document.pages[0].text,'Сумма 150 рублей')
        self.assertEqual(result.review['selected_reason'],'primary_retained')
        self.assertTrue(result.review['issues']); self.assertEqual(result.review['alternate_text'],'Сумма 180 рублей')

    def test_scan_cli_outputs_and_refuses_existing_path(self):
        out=self.dir/'out'
        cli=[str(self.path),str(out),'--ocr','tesseract','--mode','original']
        if TESSDATA: cli+=['--tessdata-dir',TESSDATA]
        self.assertEqual(main(cli),0)
        self.assertEqual(set(map(lambda x:x.name,out.iterdir())),{'scan.png','scan.pdf','scan-searchable.pdf','text.txt','result.json'})
        self.assertEqual(main(cli),2)
        self.assertIn('document',json.loads((out/'result.json').read_text()))

    def test_invalid_manual_corners(self):
        with self.assertRaises(ExtractionError):
            scan_document(self.path,self.opt,engine='tesseract',mode='manual',corners=[[0,0],[1,1],[0,1],[1,0]])
