import json
import os
import unittest
from PIL import Image, ImageDraw, ImageFont

from fic.models import ExtractionError
from fic.scan import prepare_scan, _deps


FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
TEXT = (
    "ПРОВЕРКА ДОКУМЕНТА",
    "Склад № 7. Отчёт за декабрь 2026 г.",
    "Получено 128 единиц, остаток 43.",
    "Маркировка: АБ-204, температура +16 °С.",
    "Сумма: 12 345,67 руб. Проверено 31.12.2026.",
    "Передача следующей смене после сверки.",
)


def printed_page():
    img=Image.new("RGB",(1180,800),(247,247,247))
    draw=ImageDraw.Draw(img)
    font=ImageFont.truetype(FONT,36)
    for i,line in enumerate(TEXT):
        draw.text((43,76+i*92),line,font=font,fill=(22,22,22))
    # Markers near actual sheet edges reveal if geometry clips content.
    for x,y in [(8,8),(1161,8),(1161,781),(8,781)]:
        draw.rectangle((x,y,x+10,y+10),fill=(160,25,30))
    return img


def photograph():
    cv2,np=_deps()
    page=printed_page()
    width,height=1600,1250
    expected=np.float32([[190,140],[1400,215],[1470,1070],[140,1130]])
    source=np.float32([[0,0],[page.width-1,0],[page.width-1,page.height-1],[0,page.height-1]])
    transform=cv2.getPerspectiveTransform(source,expected)
    image=cv2.warpPerspective(np.asarray(page),transform,(width,height),borderValue=(59,63,68))
    return Image.fromarray(image),expected


class ScanTest(unittest.TestCase):
    def test_original_and_exif(self):
        image=Image.new("RGB",(100,70),"white")
        ImageDraw.Draw(image).rectangle((0,0,20,20),fill="red")
        image.getexif()[274]=6
        before=image.tobytes()
        scan=prepare_scan(image,mode="original")
        self.assertEqual(scan.image.size,(70,100))
        self.assertEqual(scan.metadata["original_size"],[100,70])
        self.assertEqual(scan.metadata["oriented_size"],[70,100])
        self.assertEqual(image.tobytes(),before)
        self.assertEqual(image.getexif()[274],6)
        self.assertEqual(scan.metadata["method"],"original")
        json.dumps(scan.metadata)

    def test_auto_perspective_and_no_clipping(self):
        cv2,np=_deps()
        image,expected=photograph()
        before=image.tobytes()
        scan=prepare_scan(image)
        self.assertIn("auto-perspective",scan.metadata["method"])
        corners=np.array(scan.metadata["corners"])*np.array([image.width-1,image.height-1])
        self.assertLess(float(np.max(np.linalg.norm(corners-expected,axis=1))),12.0)
        self.assertEqual(image.tobytes(),before)
        arr=np.array(scan.image)
        markers=(arr[:,:,0]>110)&(arr[:,:,1]<80)&(arr[:,:,2]<80)
        # Ensure all four near-edge markers survive in the corrected page.
        h,w=markers.shape
        for area in [markers[:h//5,:w//5],markers[:h//5,-w//5:],markers[-h//5:,-w//5:],markers[-h//5:,:w//5]]:
            self.assertGreater(int(area.sum()),25)
        self.assertLess(scan.image.width,image.width)
        self.assertEqual(scan.metadata["corrected_size"],list(scan.image.size))

    def test_manual_perspective_bounds_and_order(self):
        _,np=_deps()
        image,expected=photograph()
        corners=(expected/np.array([image.width-1,image.height-1])).tolist()
        scan=prepare_scan(image,mode="manual",corners=corners)
        self.assertEqual(scan.metadata["method"],"manual-perspective")
        self.assertEqual(scan.metadata["angle_degrees"],0)
        full=prepare_scan(image,mode="manual",corners=[[0,0],[1,0],[1,1],[0,1]])
        self.assertEqual(full.image.size,image.size)
        # Whole-frame identity warp must not blur or move edges.
        self.assertEqual(full.image.tobytes(),image.tobytes())

    def test_invalid_manual_quads(self):
        image=Image.new("RGB",(300,300),"white")
        invalid=[
            [],None,[[0,0],[1,0],[1,1],[1,1]],[[0,0],[1,1],[1,0],[0,1]],
            [[1,0],[1,1],[0,1],[0,0]],[[0,0],[1,0],[.2,.1],[0,1]],
            [[0,0],[1,0],[1,2],[0,1]],[[0,0],[1,0],[1,1],[float("nan"),1]],
            [[0,0],[True,0],[1,1],[0,1]],[[.5,.5],[.501,.5],[.501,.501],[.5,.501]]
        ]
        for corners in invalid:
            with self.subTest(corners=corners),self.assertRaises(ExtractionError):
                prepare_scan(image,mode="manual",corners=corners)
        with self.assertRaises(ExtractionError):
            prepare_scan(image,mode="original",corners=[[0,0],[1,0],[1,1],[0,1]])

    def test_deskew_12deg_expands_full_canvas(self):
        image=printed_page().rotate(12,Image.Resampling.BICUBIC,expand=True,fillcolor=(247,247,247))
        scan=prepare_scan(image)
        self.assertEqual(scan.metadata["method"],"auto-deskew")
        self.assertAlmostEqual(scan.metadata["angle_degrees"],-12,delta=1)
        self.assertGreater(scan.image.width,image.width)
        self.assertGreater(scan.image.height,image.height)
        # Output exceeds source dimensions, hence all corners fit without cutting.
        _,np=_deps()
        arr=np.array(scan.image)
        self.assertGreater(int(((arr[:,:,0]>110)&(arr[:,:,1]<80)&(arr[:,:,2]<80)).sum()),150)

    def test_clean_blank_and_ambiguous_frames_unchanged(self):
        clean=printed_page()
        scan=prepare_scan(clean)
        self.assertEqual(scan.metadata["method"],"original")
        self.assertEqual(scan.image.tobytes(),clean.tobytes())
        blank=Image.new("RGB",(380,510),"white")
        scan=prepare_scan(blank)
        self.assertEqual(scan.metadata["method"],"original")
        self.assertEqual(scan.image.tobytes(),blank.tobytes())
        self.assertTrue(scan.metadata["warnings"])
        ambiguous=Image.new("RGB",(1500,800),"#444444")
        pen=ImageDraw.Draw(ambiguous)
        pen.rectangle((70,35,670,765),fill="white")
        pen.rectangle((830,35,1430,765),fill="white")
        result=prepare_scan(ambiguous)
        self.assertEqual(result.metadata["method"],"original")
        self.assertEqual(result.metadata["quality"]["page_detection"],"ambiguous")

    def test_partial_sheet_and_low_contrast_unchanged(self):
        for background,box in [("#444444",(0,50,900,740)),("#dddddd",(75,70,925,730))]:
            image=Image.new("RGB",(1000,800),background)
            ImageDraw.Draw(image).rectangle(box,fill="#f7f7f7")
            result=prepare_scan(image)
            self.assertEqual(result.metadata["method"],"original")
            self.assertEqual(result.image.tobytes(),image.tobytes())

    def test_pixel_limits_and_rotation_abstention(self):
        image=Image.new("RGB",(100,100),"white")
        with self.assertRaisesRegex(ExtractionError,"pixel limit"):
            prepare_scan(image,max_pixels=9999)
        skew=printed_page().rotate(-12,Image.Resampling.BICUBIC,expand=True,fillcolor=(247,247,247))
        result=prepare_scan(skew,max_pixels=skew.width*skew.height)
        self.assertEqual(result.metadata["method"],"original")
        self.assertEqual(result.image.tobytes(),skew.tobytes())
        self.assertTrue(any("pixel limit" in warning for warning in result.metadata["warnings"]))

    def test_real_ocr_after_deskew(self):
        from fic.models import Options
        from fic.ocr import OCR
        image=printed_page().rotate(12,Image.Resampling.BICUBIC,expand=True,fillcolor=(247,247,247))
        engine=OCR(Options(language="rus+eng",tessdata_dir=os.environ.get("FIC_TEST_TESSDATA"),psm=1))
        prepared=prepare_scan(image)
        text,blocks,_=engine.read(prepared.image,1)
        self.assertIn("ПРОВЕРКА ДОКУМЕНТА", text)
        self.assertIn("Получено 128 единиц", text)
        self.assertIn("12 345,67 руб.", text)
        self.assertTrue(blocks)
        w,h=prepared.image.size
        self.assertTrue(all(0<=b.bbox[0]<=b.bbox[2]<=w and 0<=b.bbox[1]<=b.bbox[3]<=h for b in blocks if b.bbox))

    def test_small_print_uses_single_bounded_enlargement(self):
        image=printed_page().resize((590,400),Image.Resampling.LANCZOS)
        image=image.rotate(-5,Image.Resampling.BICUBIC,expand=True,fillcolor=(247,247,247))
        source=image.tobytes()
        scan=prepare_scan(image)
        self.assertEqual(scan.metadata["method"],"auto-deskew")
        self.assertAlmostEqual(scan.metadata["angle_degrees"],5,delta=1)
        self.assertEqual(scan.metadata["quality"]["deskew_scale"],2.0)
        self.assertGreater(scan.image.width,image.width*1.9)
        self.assertEqual(source,image.tobytes())
        limit=500_000
        limited=prepare_scan(image,max_pixels=limit)
        self.assertEqual(limited.metadata["method"],"auto-deskew")
        self.assertEqual(limited.metadata["quality"]["deskew_scale"],1.0)
        self.assertLessEqual(limited.image.width*limited.image.height,limit)
        self.assertTrue(any("enlargement exceeds" in warning for warning in limited.metadata["warnings"]))

    def test_mode_validation(self):
        with self.assertRaises(ExtractionError):
            prepare_scan(Image.new("RGB",(100,100)),mode="invalid")


if __name__=="__main__":
    unittest.main()
