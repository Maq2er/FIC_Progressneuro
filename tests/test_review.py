import json
import random
import unittest
from unittest.mock import patch

from fic import review
from fic.review import compare_ocr, flag_text


class TestReview(unittest.TestCase):
    def assert_offsets(self, report, first, second=None):
        self.assertEqual(report["offset_unit"], "unicode_codepoint")
        self.assertEqual(report["counts"]["total"], len(report["issues"]))
        self.assertEqual(report["counts"]["total"], report["counts"]["high"] + report["counts"]["normal"])
        for key, text in (("primary", first), ("alternate", second)):
            last = 0
            for issue in report["issues"]:
                span = issue[key]
                if text is None:
                    self.assertIsNone(span)
                    continue
                self.assertLessEqual(last, span["start"])
                self.assertLessEqual(span["start"], span["end"])
                self.assertLessEqual(span["end"], len(text))
                self.assertEqual(text[span["start"]:span["end"]], span["text"])
                last = span["end"]
        self.assertEqual(json.loads(json.dumps(report, ensure_ascii=False)), report)

    def test_identical_and_whitespace(self):
        for a,b in (("", ""), ("hello", "hello"), ("A\r\n Б\t В\u00a0 1", "A БВ1"),
                    (" 12 345,67 ", "12345,67"), ("\n\t", "")):
            report = compare_ocr(a,b)
            self.assert_offsets(report,a,b)
            self.assertEqual(report["issues"], [])
            self.assertFalse(report["truncated"])

    def test_amount_exact_character(self):
        a,b = "Сумма: 12 345,67 ₽", "Сумма: 12\u00a0345,87 ₽"
        report = compare_ocr(a,b)
        self.assert_offsets(report,a,b)
        self.assertEqual(report["counts"]["substitution"],1)
        issue = report["issues"][0]
        self.assertEqual(issue["primary"]["text"], "6")
        self.assertEqual(issue["alternate"]["text"], "8")
        self.assertIn("amount",issue["reasons"])
        self.assertEqual(issue["priority"],"high")

    def test_date_and_labeled_identifier(self):
        for a,b,reason in (
            ("Дата 12.02.2024", "Дата 12.03.2024", "date"),
            ("Номер: KX-123", "Номер: KY-123", "identifier"),
            ("Идентификатор: TXT", "Идентификатор: TQT", "identifier"),
            ("№ 124", "№ 134", "numeric"),
            ("Дата: 12.02.2024", "Дата: 12-02-2024", "date"),
        ):
            report = compare_ocr(a,b)
            self.assert_offsets(report,a,b)
            self.assertTrue(report["issues"])
            self.assertTrue(all(i["priority"] == "high" for i in report["issues"]))
            self.assertIn(reason,{r for issue in report["issues"] for r in issue["reasons"]})

    def test_homoglyphs_and_plain_text(self):
        for a,b in (("ООО", "OОО"), ("AB-01", "АB-01"), ("НОМЕР 0", "НОМЕР О"), ("море", "мoре")):
            report = compare_ocr(a,b)
            self.assert_offsets(report,a,b)
            self.assertEqual(report["issues"][0]["priority"],"high")
            self.assertIn("confusable",report["issues"][0]["reasons"])
        a,b = "кошка", "кочка"
        report = compare_ocr(a,b)
        self.assert_offsets(report,a,b)
        self.assertEqual(report["issues"][0]["priority"],"normal")

    def test_insert_delete_and_whitespace_offsets(self):
        for a,b,kind in (
            ("AB\n12","AB\n132","insertion"), ("AB\n132","AB\n12","deletion"),
            ("", "💡", "insertion"), ("💡", "", "deletion"),
            ("a \n b  ", "a x\n b", "insertion"),
        ):
            report = compare_ocr(a,b)
            self.assert_offsets(report,a,b)
            self.assertEqual(report["counts"][kind],1)
            issue = report["issues"][0]
            key = "primary" if kind == "insertion" else "alternate"
            self.assertEqual(issue[key]["start"], issue[key]["end"])
            self.assertEqual(issue[key]["text"], "")

    def test_unicode_and_whitespace_mapping(self):
        a,b = "😀е́ \r\n 53,67", "😀é 53,87"
        report = compare_ocr(a,b, primary_engine="one", alternate_engine="two")
        self.assert_offsets(report,a,b)
        self.assertEqual(report["primary_engine"],"one")
        self.assertEqual(report["alternate_engine"],"two")
        self.assertTrue(any("6" in i["primary"]["text"] for i in report["issues"]))
        # Canonically equivalent strings are still distinct OCR outputs.
        self.assertTrue(compare_ocr("е\u0301","é")["issues"])

    def test_mixed_identifier_without_claiming_error(self):
        a = "пример АB-123 и AC-42, затем OОО; просто русский."
        report = flag_text(a)
        self.assert_offsets(report,a)
        self.assertEqual([i["primary"]["text"] for i in report["issues"]], ["АB-123", "OОО"])
        self.assertTrue(all(i["evidence"] == "suspected" for i in report["issues"]))
        self.assertEqual(report["counts"]["mixed_identifier"],2)
        limited = flag_text(a, max_issues=1)
        self.assertTrue(limited["truncated"])
        self.assertIn("issue_limit_reached",limited["warnings"])

    def test_limits_and_large_inputs(self):
        source = "X"*5_000_000
        report = compare_ocr(source, source)
        self.assertTrue(report["truncated"])
        self.assertEqual(report["issues"], [])
        self.assertIn("primary_input_truncated",report["warnings"])
        self.assertIn("alternate_input_truncated",report["warnings"])
        report = compare_ocr("a"*5_000_000, "b"*5_000_000, max_issues=2)
        self.assertEqual(len(report["issues"]),2)
        self.assertIn("issue_limit_reached",report["warnings"])
        self.assertIn("bounded_alignment",report["warnings"])
        self.assertTrue(report["truncated"])
        self.assert_offsets(report,"a"*5_000_000,"b"*5_000_000)
        self.assertIn("issue_limit_clamped",compare_ocr("","",max_issues=5000)["warnings"])
        self.assertTrue(compare_ocr("A","B",max_issues=0)["truncated"])
        self.assertFalse(compare_ocr("A","A",max_issues=0)["truncated"])
        with self.assertRaises(ValueError):
            compare_ocr("A","A",max_issues=-1)

    def test_work_budget(self):
        with patch.object(review,"_MAX_ALIGNMENT_WORK",0):
            report = compare_ocr("abc","xyz")
        self.assertIn("alignment_work_limited", report["warnings"])
        self.assert_offsets(report,"abc","xyz")

    def test_long_local_anchor(self):
        base = "start:" + "1234567890abcdef"*120
        a = base + "A" + ("0123456789"*100) + "B" + "tail"
        b = base + "AX" + ("0123456789"*100) + "C" + "tail"
        report = compare_ocr(a,b)
        self.assert_offsets(report,a,b)
        self.assertEqual(report["counts"]["insertion"],1)
        self.assertEqual(report["counts"]["substitution"],1)

    def test_determinism_and_covering_all_differences(self):
        rng = random.Random(42)
        alphabet = "аАa0🧪é\u0301\n\r "
        for n in (0, 3, 10, 40, 1000):
            for _ in range(8):
                a = "".join(rng.choices(alphabet,k=n))
                b = "".join(rng.choices(alphabet,k=n))
                report = compare_ocr(a,b,max_issues=1000)
                self.assert_offsets(report,a,b)
                self.assertEqual(report,compare_ocr(a,b,max_issues=1000))
                # Every untouched range must be equal modulo whitespace; even
                # broad fallback ranges must account for the differences.
                self.assertFalse(report["truncated"])
                apos=bpos=0
                for issue in report["issues"]:
                    first,second = issue["primary"],issue["alternate"]
                    self.assertEqual("".join(a[apos:first["start"]].split()),
                                     "".join(b[bpos:second["start"]].split()))
                    apos,bpos = first["end"],second["end"]
                self.assertEqual("".join(a[apos:].split()),"".join(b[bpos:].split()))


if __name__ == "__main__":
    unittest.main()
