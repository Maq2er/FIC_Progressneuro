"""Optional explicit offline PP-OCRv5 Cyrillic ONNX CPU backend."""
from pathlib import Path
import hashlib
import math
from PIL import Image, ImageOps

from .models import Block, ExtractionError

# Known model files used in the tested RapidOCR 3.10.1 configuration.
MODEL_FILES = {
    "Det": ("ch_PP-OCRv5_det_mobile.onnx", "4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae"),
    "Cls": ("ch_ppocr_mobile_v2.0_cls_mobile.onnx", "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
    "Rec": ("cyrillic_PP-OCRv5_rec_mobile.onnx", "90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711"),
}

class Rapid:
    """One lazy reused engine per document; local verified weight files required."""
    name = "rapidocr_ppocrv5_cyrillic"
    def __init__(self, models_dir: str | Path):
        self.models_dir = Path(models_dir)
        self.engine = None

    def _load(self):
        if self.engine is not None:
            return
        paths = {}
        for role, (name, expected_hash) in MODEL_FILES.items():
            path = self.models_dir / name
            if not path.is_file():
                raise ExtractionError(f"Missing RapidOCR model: {name}. Prepare local model files before offline use.")
            if path.stat().st_size > 20_000_000 or hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
                raise ExtractionError(f"RapidOCR model checksum mismatch: {name}. Use the verified model edition.")
            paths[role] = str(path.resolve())
        try:
            import onnxruntime
            onnxruntime.disable_telemetry_events()
            from rapidocr import EngineType, LangDet, LangRec, ModelType, OCRVersion, RapidOCR
        except ImportError as e:
            raise ExtractionError("RapidOCR optional dependency missing. Install fic-progressneuro[rapid].") from e
        params = {
            "Global.model_root_dir": str(self.models_dir.resolve()),
            "Global.log_level": "warning",
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "EngineConfig.onnxruntime.use_cuda": False,
            "EngineConfig.onnxruntime.use_dml": False,
            "Det.engine_type": EngineType.ONNXRUNTIME,
            "Det.lang_type": LangDet.MULTI,
            "Det.model_type": ModelType.MOBILE,
            "Det.ocr_version": OCRVersion.PPOCRV5,
            "Rec.engine_type": EngineType.ONNXRUNTIME,
            "Rec.lang_type": LangRec.CYRILLIC,
            "Rec.model_type": ModelType.MOBILE,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Cls.engine_type": EngineType.ONNXRUNTIME,
            **{f"{role}.model_path": value for role, value in paths.items()},
        }
        try:
            self.engine = RapidOCR(params=params)
        except Exception as e:
            raise ExtractionError("Could not initialize RapidOCR local CPU models.") from e

    def read(self, image: Image.Image, page: int):
        self._load()
        import numpy as np
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA") or "transparency" in image.info:
            rgba = image.convert("RGBA")
            image = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba)
        # RapidOCR ndarray API uses OpenCV BGR order.
        array = np.ascontiguousarray(np.array(image.convert("RGB"))[:,:,::-1])
        try:
            result = self.engine(array)
        except Exception as e:
            raise ExtractionError("RapidOCR failed to process the image.") from e
        blocks = []
        if result.boxes is not None:
            for index, (box, text, score) in enumerate(zip(result.boxes, result.txts, result.scores), 1):
                left = max(0, math.floor(float(min(box[:,0]))))
                top = max(0, math.floor(float(min(box[:,1]))))
                right = min(image.width, math.ceil(float(max(box[:,0]))))
                bottom = min(image.height, math.ceil(float(max(box[:,1]))))
                blocks.append(Block(f"p{page}:rapidocr:{index}", page, "ocr_line", self.name,
                                    text, [left, top, right, bottom], round(float(score)*100,2)))
        return "\n".join(b.text for b in blocks), blocks, list(image.size)
