"""Local integration: run with FIC's Python environment."""
import http.client
import json
from pathlib import Path
import threading
import tempfile
import unittest
import os
from unittest.mock import patch
from urllib.parse import quote
from fic.web import Workspace, run_worker, safe_name
from fic import Options

SAMPLES = None
class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global SAMPLES
        if os.environ.get('FIC_SAMPLES'):
            SAMPLES = Path(os.environ['FIC_SAMPLES'])
        else:
            from test_pipeline import sample_image
            from reportlab.pdfgen import canvas
            cls.fixture_dir = tempfile.TemporaryDirectory()
            SAMPLES = Path(cls.fixture_dir.name)
            sample_image('Контрольный документ\nПроверка OCR 31.12.2026\nНомер АБ-204, сумма 150 рублей.', size=(1600, 420), font_size=44).save(SAMPLES/'ru-clean.png')
            pdf = canvas.Canvas(str(SAMPLES/'native.pdf'))
            pdf.drawString(40, 750, 'Native PDF text page 1')
            pdf.save()
            (SAMPLES/'bad.pdf').write_bytes(b'%PDF-1.7 invalid')
            (SAMPLES/'legacy.txt').write_bytes('Отчёт\nСумма 12 345,67 руб.'.encode('cp1251'))
            cls.addClassCleanup(cls.fixture_dir.cleanup)
        cls.server = Workspace(0, Options(tessdata_dir=os.environ.get('FIC_TESSDATA') or os.environ.get('FIC_TEST_TESSDATA')), None)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.host = f'127.0.0.1:{cls.server.server_port}'
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=100)
        connection.request(method, path, body=body, headers=headers or {})
        response=connection.getresponse(); status=response.status; raw=response.read(); connection.close(); return status,raw
    def upload(self, name, data, **extra):
        headers={'Origin':self.server.origin,'Content-Type':'application/octet-stream','X-FIC-Request':'1','X-FIC-Filename':quote(name),'X-FIC-Engine':'tesseract'}; headers.update(extra)
        status,body=self.request('POST','/api/extract',data,headers);return status,json.loads(body)
    def test_native_pdf(self):
        status,body=self.upload('native.pdf',(SAMPLES/'native.pdf').read_bytes());self.assertEqual(status,200);self.assertEqual(body['document']['pages'][0]['source'],'pdf_native');self.assertTrue(body['document']['chunks']);self.assertTrue(body['pdfPreview']);self.assertGreaterEqual(body['elapsedSeconds'],0)
        self.assertNotIn('/tmp/fic-web-',json.dumps(body))
    def test_real_cyrillic(self):
        status,body=self.upload('ru-clean.png',(SAMPLES/'ru-clean.png').read_bytes());self.assertEqual(status,200);self.assertRegex(body['text'],r'[А-Яа-яЁё]{4,}');self.assertEqual(body['document']['pages'][0]['source'],'ocr');self.assertTrue(body['document']['chunks'])
    def test_expected_error(self):
        status,body=self.upload('bad.pdf',(SAMPLES/'bad.pdf').read_bytes());self.assertEqual(status,422);self.assertIn('PDF',body['error']);self.assertNotIn('/tmp/',body['error'])
    def test_reject_cross_site(self):
        status,_=self.upload('x.txt',b'abc',Origin='http://example.test');self.assertEqual(status,403)
        status,_=self.request('GET','/',headers={'Host':'evil.test'});self.assertEqual(status,403)
        status,_=self.request('POST','/api/extract',b'abc',headers={'Origin':self.server.origin});self.assertEqual(status,403)
    def test_size_content_and_unavailable_rapid(self):
        status,_=self.upload('x.txt',b'abc',**{'Content-Length':str(self.server.options.limits.max_file_bytes+1)});self.assertEqual(status,413)
        status,_=self.upload('x.txt',b'abc',**{'Content-Type':'text/plain'});self.assertEqual(status,415)
        status,_=self.upload('x.txt',b'abc',**{'X-FIC-Engine':'rapidocr'});self.assertEqual(status,400)
    def test_legacy_encodings(self):
        data = (SAMPLES/'legacy.txt').read_bytes()
        status, _ = self.upload('legacy.txt', data)
        self.assertEqual(status, 422)
        status, result = self.upload('legacy.txt', data, **{'X-FIC-Encoding':'cp1251'})
        self.assertEqual(status, 200)
        self.assertRegex(result['text'], r'[А-Яа-яЁё]{4,}')
        status, _ = self.upload('legacy.txt', data, **{'X-FIC-Encoding':'utf-16'})
        self.assertEqual(status, 400)
    def test_sequential_uploads_never_report_busy_after_result(self):
        for i in range(12):
            status, result = self.upload('sequence.txt', f'Строка {i}'.encode())
            self.assertEqual(status, 200)
            self.assertIn(f'Строка {i}', result['text'])
    def test_real_scan_endpoint(self):
        import base64
        data=(SAMPLES/'ru-clean.png').read_bytes()
        headers={'Origin':self.server.origin,'Content-Type':'application/octet-stream','X-FIC-Request':'1',
                 'X-FIC-Filename':'scan.png','X-FIC-Engine':'tesseract','X-FIC-Scan-Mode':'auto'}
        status,body=self.request('POST','/api/scan',data,headers)
        self.assertEqual(status,200);result=json.loads(body)
        self.assertEqual(result['document']['pages'][0]['ocr_engine'],'tesseract')
        self.assertEqual(result['scan']['pdf_kind'],'raster_only')
        self.assertTrue(base64.b64decode(result['scanPdf']).startswith(b'%PDF'))
        self.assertTrue(base64.b64decode(result['searchablePdf']).startswith(b'%PDF'))
        self.assertTrue(base64.b64decode(result['scanPreview']).startswith(b'\x89PNG'))
        self.assertRegex(result['text'],r'[А-Яа-яЁё]{4,}')
        headers['X-FIC-Scan-Mode']='manual';headers['X-FIC-Corners']='[[0,0],[1,0],[1,1]]'
        status,_=self.request('POST','/api/scan',data,headers);self.assertEqual(status,400)
        headers['Origin']='https://example.invalid';status,_=self.request('POST','/api/scan',data,headers);self.assertEqual(status,403)
    def test_worker_deadline(self):
        with patch('fic.web.JOB_TIMEOUT', 0.001):
            status, body = run_worker(SAMPLES/'ru-clean.png', self.server.options, 'tesseract', None)
        self.assertEqual(status, 504)
        self.assertIn('время', body['error'])
    def test_safe_filename(self):
        self.assertEqual(safe_name(quote(r'../секрет/данные.txt')),'данные.txt');self.assertEqual(safe_name(quote('CON.txt')),'_CON.txt');self.assertRaises(ValueError,safe_name,'virus.exe')
        status,body=self.upload('../секрет/report.txt','проверка'.encode());self.assertEqual(status,200);self.assertEqual(body['document']['filename'],'report.txt')
if __name__=='__main__':unittest.main()
