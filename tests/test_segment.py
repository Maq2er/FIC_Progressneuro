import unittest
from fic.models import Block, Page
from fic.segment import chunks_for

class TestSegment(unittest.TestCase):
    def test_explicit_heading_and_lexical_boundary(self):
        titles = ["Снабжение", "Маркетинг"]
        supply = "Поставщик доставляет сырьё партиями согласно графику закупок и проверке остатков."
        supply2 = "Поставщик доставляет сырьё; графику закупок соответствуют остатки, партия и проверка."
        marketing = "Реклама продвигает коллекцию продукции через публикации авторов, аудиторию и видеоролики."
        legal = "Договор подписывают руководители отдела после рассмотрения условий контрагентов."
        blocks=[Block("a",1,"heading","pdf_native",titles[0]),
                Block("b",1,"paragraph","pdf_native",supply),
                Block("c",1,"paragraph","pdf_native",supply2),
                Block("d",2,"heading","pdf_native",titles[1]),
                Block("e",2,"paragraph","pdf_native",marketing),
                Block("f",2,"paragraph","pdf_native",legal)]
        chunks=chunks_for([Page(1,"pdf_native","",blocks[:3]), Page(2,"pdf_native","",blocks[3:])])
        self.assertEqual([[r["block_id"] for r in c["references"]] for c in chunks],[["a","b","c"],["d","e"],["f"]])
        self.assertEqual(chunks[1]["title"],titles[1])
        self.assertEqual(chunks[1]["references"][1]["page"],2)

    def test_long_blocks_split_exactly_and_source_separated(self):
        text = ("  Один абзац с сохранением пробелов и переносов.\n" * 10) + "A"*155
        blocks=[Block("original",1,"paragraph","pdf_native",text),
                Block("scan",1,"ocr_line","ocr","Нативный дубль")]
        limit=80
        chunks=chunks_for([Page(1,"pdf_hybrid","",blocks)],limit)
        self.assertTrue(all(len(chunk["text"])<=limit for chunk in chunks))
        slices=[text[r["start"]:r["end"]] for c in chunks for r in c["references"] if r["block_id"]=="original"]
        self.assertEqual("".join(slices),text)
        self.assertEqual(chunks[-1]["references"][0]["block_id"],"scan")
        for c in chunks:
            self.assertEqual(c["text"],"\n\n".join(next(b.text for b in blocks if b.id==r["block_id"])[r["start"]:r["end"]] for r in c["references"]))

if __name__=="__main__":
    unittest.main()
