"""Small synthetic fixtures; no document leaves the local machine."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
from fic import Options, ExtractionError
from fic import batch
from fic.models import Block

FONT = os.environ.get("FIC_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
TESSDATA = os.environ.get("FIC_TEST_TESSDATA")


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.output = self.root / "output"
        self.source.mkdir()
        self.text = self.source / "Акт.txt"
        self.text.write_text("Русский текст: сумма 42", encoding="utf-8")

    def png(self, name="скан.png"):
        target = self.source / name
        image = Image.new("RGB", (1600, 340), "white")
        ImageDraw.Draw(image).text((60, 55), "Документ принят. Номер 42",
                                  font=ImageFont.truetype(FONT, 54), fill="black")
        image.save(target)
        return target

    def receipt(self, manifest, name):
        item = next(item for item in manifest["files"] if item["input"] == name)
        return json.loads((self.output / item["output"]).read_text(encoding="utf-8")), item

    def test_native_mixture_error_resume_and_sorted_manifest(self):
        (self.source / "a.html").write_text("<p>Отчёт</p>", encoding="utf-8")
        (self.source / "broken.pdf").write_bytes(b"not a pdf")
        subdir = self.source / "nested"
        subdir.mkdir()
        (subdir / "ignored.txt").write_text("private nested data")
        (self.source / ".hidden.txt").write_text("private hidden data")
        (self.source / "unknown.dat").write_text("unsupported")
        old_hash = hashlib.sha256(self.text.read_bytes()).hexdigest()
        manifest = batch.run_batch(self.source, self.output)
        self.assertEqual([x["input"] for x in manifest["files"]], ["a.html", "broken.pdf", "Акт.txt"])
        ok, item = self.receipt(manifest, self.text.name)
        self.assertEqual(item["status"], "ok")
        self.assertEqual(item["sha256"], old_hash)
        self.assertEqual(ok["result"]["pages"][0]["text"], self.text.read_text(encoding="utf-8"))
        self.assertEqual(item["output_sha256"], hashlib.sha256((self.output / item["output"]).read_bytes()).hexdigest())
        failed, old_failure = self.receipt(manifest, "broken.pdf")
        self.assertEqual(failed["status"], "error")
        self.assertIsNone(failed["result"])
        previous = (self.output / item["output"]).read_bytes()
        with patch("fic.batch.extract", wraps=batch.extract) as extraction:
            resumed = batch.run_batch(self.source, self.output, resume=True)
            self.assertEqual(extraction.call_count, 1)
        self.assertEqual(previous, (self.output / item["output"]).read_bytes())
        self.assertEqual(self.receipt(resumed, "broken.pdf")[0]["status"], "error")
        self.assertEqual(self.text.read_text(encoding="utf-8"), "Русский текст: сумма 42")
        self.assertNotIn(str(self.root), json.dumps(resumed, ensure_ascii=False))
        self.assertEqual(len(list(self.output.glob("result-*.json"))), 3)
        self.assertFalse((self.output / batch.LOCK).exists())

    def test_actual_russian_ocr_with_bad_pdf(self):
        if not shutil.which("tesseract") or not Path(FONT).is_file():
            self.skipTest("Tesseract or font unavailable")
        command = ["tesseract"] + (["--tessdata-dir", TESSDATA] if TESSDATA else []) + ["--list-langs"]
        if "rus" not in subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines():
            self.skipTest("Russian Tesseract pack unavailable")
        scan = self.png()
        (self.source / "error.pdf").write_bytes(b"invalid pdf")
        before = scan.read_bytes()
        opts = Options(tessdata_dir=TESSDATA, psm=6)
        manifest = batch.run_batch(self.source, self.output, opts)
        result, item = self.receipt(manifest, scan.name)
        self.assertEqual(item["status"], "ok")
        self.assertIn("Документ принят", result["result"]["pages"][0]["text"])
        self.assertEqual(result["result"]["pages"][0]["ocr_engine"], "tesseract")
        self.assertEqual(scan.read_bytes(), before)
        self.assertEqual(self.receipt(manifest, "error.pdf")[0]["status"], "error")

    def test_resume_retries_failed_file_and_recovers_success(self):
        second = self.source / "second.txt"
        second.write_text("second", encoding="utf-8")
        original = batch.extract
        def flaky(path, *args, **kwargs):
            if path.name == second.name:
                raise ExtractionError("Temporary extraction error.")
            return original(path, *args, **kwargs)
        with patch("fic.batch.extract", side_effect=flaky):
            first = batch.run_batch(self.source, self.output)
        complete, item = self.receipt(first, self.text.name)
        assert complete["status"] == "ok"
        before = (self.output / item["output"]).read_bytes()
        with patch("fic.batch.extract", wraps=original) as extraction:
            resumed = batch.run_batch(self.source, self.output, resume=True)
            self.assertEqual(extraction.call_count, 1)
        self.assertTrue(all(x["status"] == "ok" for x in resumed["files"]))
        self.assertEqual((self.output / item["output"]).read_bytes(), before)

    def test_detects_input_edit_after_snapshot(self):
        original = batch.extract
        def edit_source(path, *args, **kwargs):
            result = original(path, *args, **kwargs)
            self.text.write_text("changed during processing", encoding="utf-8")
            return result
        with patch("fic.batch.extract", side_effect=edit_source):
            with self.assertRaisesRegex(ExtractionError, "changed during"):
                batch.run_batch(self.source, self.output)
        with self.assertRaisesRegex(ExtractionError, "changed"):
            batch.run_batch(self.source, self.output, resume=True)

    def test_model_change_rejects_resume(self):
        models = self.root / "models"
        models.mkdir()
        (models / "rus.traineddata").write_bytes(b"first model")
        opts = Options(tessdata_dir=str(models), psm=6)
        batch.run_batch(self.source, self.output, opts)
        (models / "rus.traineddata").write_bytes(b"changed model")
        with self.assertRaisesRegex(ExtractionError, "changed"):
            batch.run_batch(self.source, self.output, opts, resume=True)

    def test_resume_rejects_changed_settings_or_files_and_output_collision(self):
        manifest = batch.run_batch(self.source, self.output)
        _, item = self.receipt(manifest, self.text.name)
        result_path = self.output / item["output"]
        before = result_path.read_bytes()
        with self.assertRaisesRegex(ExtractionError, "not empty"):
            batch.run_batch(self.source, self.output)
        with self.assertRaisesRegex(ExtractionError, "changed"):
            batch.run_batch(self.source, self.output, Options(psm=6), resume=True)
        self.text.write_text("new content", encoding="utf-8")
        with self.assertRaisesRegex(ExtractionError, "changed"):
            batch.run_batch(self.source, self.output, resume=True)
        self.assertEqual(result_path.read_bytes(), before)
        self.text.write_text("Русский текст: сумма 42", encoding="utf-8")
        result_path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ExtractionError):
            batch.run_batch(self.source, self.output, resume=True)
        self.assertEqual(result_path.read_text(), "{}")

    def test_resume_recovers_receipt_published_before_manifest_update(self):
        original = batch._atomic_json
        def crash(path, data, **kwargs):
            if path.name == batch.MANIFEST and kwargs.get("replace"):
                raise KeyboardInterrupt
            original(path, data, **kwargs)
        with patch("fic.batch._atomic_json", side_effect=crash):
            with self.assertRaises(KeyboardInterrupt):
                batch.run_batch(self.source, self.output)
        receipt_path = next(self.output.glob("result-*.json"))
        before = receipt_path.read_bytes()
        with patch("fic.batch.extract", side_effect=AssertionError("Already complete")):
            manifest = batch.run_batch(self.source, self.output, resume=True)
        self.assertEqual(receipt_path.read_bytes(), before)
        self.assertEqual(manifest["files"][0]["status"], "ok")

    def test_collision_limit_and_directory_overlap_preflight(self):
        second = self.source / "акт.TXT"
        try:
            with second.open("x", encoding="utf-8") as file:
                file.write("separate")
        except FileExistsError:
            self.skipTest("Filesystem is case insensitive")
        with self.assertRaisesRegex(ExtractionError, "collide"):
            batch.run_batch(self.source, self.output)
        second.unlink()
        (self.source / "second.txt").write_text("2")
        with self.assertRaisesRegex(ExtractionError, "Too many"):
            batch.run_batch(self.source, self.output, maximum=1)
        with self.assertRaisesRegex(ExtractionError, "separate"):
            batch.run_batch(self.source, self.source / "output")
        self.assertFalse(self.output.exists())

    def test_refuses_symlinks_and_unrelated_outputs(self):
        link = self.source / "link.pdf"
        try:
            link.symlink_to(self.text)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks not available")
        with self.assertRaisesRegex(ExtractionError, "symlink"):
            batch.run_batch(self.source, self.output)
        link.unlink()
        alias = self.root / "alias"
        alias.symlink_to(self.source, target_is_directory=True)
        with self.assertRaisesRegex(ExtractionError, "Symlinks"):
            batch.run_batch(alias, self.output)
        self.output.mkdir()
        (self.output / "unrelated.json").write_text("mine")
        with self.assertRaisesRegex(ExtractionError, "unrelated"):
            batch.run_batch(self.source, self.output)
        self.assertEqual((self.output / "unrelated.json").read_text(), "mine")

    def test_one_rapid_backend_reused_per_run(self):
        if not Path(FONT).is_file():
            self.skipTest("Fixture font unavailable")
        self.png("first.png")
        self.png("second.png")
        models = self.root / "models"
        models.mkdir()
        class LocalDouble:
            name = "test_backend"
            def __init__(self):
                self.calls = 0
            def read(self, image, page):
                self.calls += 1
                return "Тест", [Block("p1:test", page, "ocr_line", self.name, "Тест")], list(image.size)
        instance = LocalDouble()
        with patch("fic.rapid.Rapid", return_value=instance) as constructor:
            manifest = batch.run_batch(self.source, self.output, engine="rapidocr", rapid_models_dir=models)
        self.assertEqual(constructor.call_count, 1)
        self.assertEqual(instance.calls, 2)
        self.assertTrue(all(item["status"] == "ok" for item in manifest["files"]))

    def test_cli_partial_failure_and_resume(self):
        (self.source / "invalid.pdf").write_bytes(b"not PDF")
        command = [sys.executable, "-m", "fic.batch", str(self.source), str(self.output)]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("1 succeeded, 1 failed", result.stdout)
        self.assertEqual(subprocess.run(command + ["--resume"], capture_output=True).returncode, 2)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
