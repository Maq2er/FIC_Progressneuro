"""Conservative document-photo geometry correction (CPU; no I/O)."""
from __future__ import annotations

from dataclasses import dataclass
import math
from PIL import Image, ImageOps

from .models import ExtractionError


@dataclass
class PreparedScan:
    image: Image.Image
    metadata: dict


def _deps():
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise ExtractionError("Scan correction requires the optional [scan] dependencies (OpenCV).") from exc
    return cv2, np


def _pixels(size, max_pixels):
    if not isinstance(max_pixels, int) or isinstance(max_pixels, bool) or max_pixels <= 0:
        raise ExtractionError("Scan pixel limit must be a positive integer.")
    if min(size) < 1 or size[0] * size[1] > max_pixels:
        raise ExtractionError(f"Image exceeds scan pixel limit ({max_pixels:,}) or is empty.")


def _oriented_rgb(image):
    oriented = ImageOps.exif_transpose(image)
    if oriented.mode in ("RGBA", "LA") or "transparency" in oriented.info:
        rgba = oriented.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
    return oriented.convert("RGB")


def _manual_points(corners, width, height, np):
    if not isinstance(corners, (list, tuple)) or len(corners) != 4:
        raise ExtractionError("Manual scan requires four corners in TL, TR, BR, BL order.")
    for point in corners:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not 0 <= value <= 1 for value in point
        ):
            raise ExtractionError("Manual corners must be finite normalized [0..1] x,y positions.")
    points = np.float32(corners) * np.float32([width - 1, height - 1])
    if not _valid_quad(points, width, height, np, min_fraction=0.02):
        raise ExtractionError("Manual corners do not form a usable, ordered, convex TL–TR–BR–BL quadrilateral.")
    return points


def _valid_quad(points, width, height, np, min_fraction):
    edges = np.roll(points, -1, axis=0) - points
    next_edges = np.roll(edges, -1, axis=0)
    cross = edges[:, 0] * next_edges[:, 1] - edges[:, 1] * next_edges[:, 0]
    if min(cross) <= 0:
        return False
    lengths = np.linalg.norm(edges, axis=1)
    if min(lengths) < max(7, min(width, height) * 0.025):
        return False
    area = 0.5 * abs(float(np.sum(points[:,0]*np.roll(points[:,1],-1)-points[:,1]*np.roll(points[:,0],-1))))
    if area < min_fraction * width * height:
        return False
    # Reject swapped, rotated, and nearly degenerate names/order.
    if not (points[0,0] < points[1,0] and points[3,0] < points[2,0]
            and points[0,1] < points[3,1] and points[1,1] < points[2,1]):
        return False
    angles = np.degrees(np.arccos(np.clip(
        -np.sum(edges * next_edges, axis=1) / (lengths * np.roll(lengths,-1)), -1, 1
    )))
    return bool(min(angles) >= 25 and max(angles) <= 155)


def _ordered(points, np):
    # For modestly rotated rectangular pages, cyclic order plus the smallest
    # normalized x+y yields TL; reject ambiguous/perspective extremes downstream.
    center = points.mean(axis=0)
    angles = np.arctan2(points[:,1]-center[1], points[:,0]-center[0])
    points = points[np.argsort(angles)]
    span = np.maximum(np.ptp(points,axis=0),1)
    tl = int(np.argmin(np.sum((points-points.min(axis=0))/span,axis=1)))
    return np.roll(points,-tl,axis=0)


def _small(gray, cv2, max_side=1200):
    scale = min(1.0, max_side / max(gray.shape))
    if scale == 1:
        return gray, 1.0
    return cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), scale


def _detect(gray, cv2, np):
    """Only accept substantial isolated, bright paper surrounded by darker material."""
    small, scale = _small(gray, cv2)
    height, width = small.shape
    if min(height,width) < 100:
        return None, {"page_detection": "too_small"}
    blurred = cv2.GaussianBlur(small, (5,5), 0)
    _, bright = cv2.threshold(blurred,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU)
    closed = cv2.morphologyEx(bright,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8))
    # Bright connected region is preferable to a text box or unrelated Canny rectangle.
    contours, _ = cv2.findContours(closed,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    candidates=[]
    for contour in sorted(contours,key=cv2.contourArea,reverse=True)[:6]:
        area = cv2.contourArea(contour)/(width*height)
        if not 0.30 <= area <= 0.94:
            continue
        perimeter=cv2.arcLength(contour,True)
        if perimeter <= 0:
            continue
        for epsilon in (0.012,0.02,0.035):
            quad=cv2.approxPolyDP(contour,epsilon*perimeter,True)
            if len(quad)!=4 or not cv2.isContourConvex(quad):
                continue
            points=_ordered(quad.reshape(4,2).astype(np.float32),np)
            if not _valid_quad(points,width,height,np,min_fraction=.27):
                continue
            margin=max(2,round(min(width,height)*.007))
            if (points[:,0].min()<=margin or points[:,0].max()>=width-1-margin
                    or points[:,1].min()<=margin or points[:,1].max()>=height-1-margin):
                # Page is already filling the image or truncated; don't invent a crop.
                continue
            poly=np.zeros_like(small)
            cv2.fillConvexPoly(poly,points.astype(np.int32),255)
            kernel=np.ones((max(5,round(min(width,height)*.025))|1,)*2,np.uint8)
            inside=cv2.erode(poly,kernel)>0
            outside=(cv2.dilate(poly,kernel)>0)&(poly==0)
            if not inside.any() or not outside.any():
                continue
            inner=float(np.median(small[inside]))
            outer=float(np.median(small[outside]))
            contrast=inner-outer
            if inner<148 or contrast<36:
                continue
            # Verify all perimeter sides have local foreground/background contrast.
            # A median alone could accept a single shadow edge.
            center=points.mean(axis=0)
            side_diffs=[]
            for first,last in zip(points,np.roll(points,-1,axis=0)):
                midpoint=(first+last)/2
                direction=center-midpoint
                direction/=np.linalg.norm(direction)
                offsets=max(3,min(width,height)*.015)
                samples=[]
                for t in (0.25,0.5,0.75):
                    anchor=first+(last-first)*t
                    ins=np.rint(anchor+direction*offsets).astype(int)
                    outs=np.rint(anchor-direction*offsets).astype(int)
                    if 0<=outs[0]<width and 0<=outs[1]<height:
                        samples.append(float(small[ins[1],ins[0]])-float(small[outs[1],outs[0]]))
                side_diffs.append(float(np.median(samples)) if samples else 0)
            if min(side_diffs)<22:
                continue
            polygon_area=cv2.contourArea(points)/(width*height)
            if abs(polygon_area-area)>.06:
                continue
            quality={"page_detection":"accepted","page_fraction":round(polygon_area,3),
                     "border_contrast":round(contrast,1),
                     "weakest_side_contrast":round(min(side_diffs),1)}
            candidates.append((polygon_area,points/scale,quality))
            break
    if not candidates:
        return None,{"page_detection":"not_confident"}
    candidates.sort(key=lambda c:c[0],reverse=True)
    # Disjoint plausible pages at comparable size: no arbitrary page selection.
    if len(candidates)>1 and candidates[1][0] > candidates[0][0]*.75:
        return None,{"page_detection":"ambiguous"}
    _,points,quality=candidates[0]
    # The boundary estimate came from a downsampled image. Reserve a tiny margin
    # rather than shaving off ink printed flush against a physical sheet edge.
    offset=points-points.mean(axis=0)
    points=points+offset/np.linalg.norm(offset,axis=1)[:,None]*(2.0/scale)
    points=np.clip(points,[0,0],[gray.shape[1]-1,gray.shape[0]-1]).astype(np.float32)
    return points,quality


def _warp(image, points, max_pixels, cv2, np):
    top,right,bottom,left=np.linalg.norm(np.roll(points,-1,axis=0)-points,axis=1)
    # Opposing edge maxima preserve resolution rather than compressing a distant side.
    width=max(2,math.ceil(max(top,bottom))+1)
    height=max(2,math.ceil(max(left,right))+1)
    _pixels((width,height),max_pixels)
    destination=np.float32([[0,0],[width-1,0],[width-1,height-1],[0,height-1]])
    matrix=cv2.getPerspectiveTransform(points.astype(np.float32),destination)
    corrected=cv2.warpPerspective(image,matrix,(width,height),flags=cv2.INTER_LINEAR,
                                  borderMode=cv2.BORDER_CONSTANT,borderValue=(255,255,255))
    return corrected


def _skew(gray, cv2, np):
    """Find a stable common text baseline via connected glyph projection."""
    small,source_scale = _small(gray,cv2,1100)
    height,width=small.shape
    if min(height,width)<80:
        return 0.0,{"deskew":"too_small"}
    # Adaptive threshold accommodates gradual lighting variation; border or solid
    # graphics are rejected by the character-size/component filters.
    block=max(15,min(61,(min(height,width)//20)|1))
    ink=cv2.adaptiveThreshold(small,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                             cv2.THRESH_BINARY_INV,block,11)
    count,_,stats,centers=cv2.connectedComponentsWithStats(ink,8)
    sizes=stats[1:]
    xy=centers[1:]
    if count<30:
        return 0.0,{"deskew":"insufficient_text"}
    ws,hs,areas=sizes[:,2],sizes[:,3],sizes[:,4]
    plausible=(hs>=4)&(hs<=height*.075)&(ws>=2)&(ws<=width*.085)&(areas>=8)&(areas<width*height*.002)&(ws<=hs*3.5)
    if int(plausible.sum())<30:
        return 0.0,{"deskew":"insufficient_text"}
    typical=float(np.median(hs[plausible]))
    plausible&=(hs>=max(3,typical*.58))&(hs<=typical*1.65)
    xy=xy[plausible]
    if len(xy)<30 or np.ptp(xy[:,0])<width*.24 or np.ptp(xy[:,1])<typical*2.7:
        return 0.0,{"deskew":"insufficient_text_rows"}
    # Projection profiles: best angle aligns glyph centers with horizontal rows.
    # Continuous smoothing suppresses bin-boundary effects.
    xy-=np.mean(xy,axis=0)
    step=max(1.0,typical*.26)
    angles=np.arange(-20,20.01,.5)
    scores=[]
    for angle in angles:
        rad=math.radians(float(angle))
        ys=xy[:,1]*math.cos(rad)-xy[:,0]*math.sin(rad)
        bins=np.rint((ys+width+height)/step).astype(int)
        histogram=np.bincount(bins,minlength=int(2*(width+height)/step)+3).astype(float)
        smooth=np.convolve(histogram,[.25,.5,.25],mode="same")
        scores.append(float(np.dot(smooth,smooth)))
    index=int(np.argmax(scores))
    angle=float(angles[index])
    baseline=scores[len(scores)//2]
    gain=scores[index]/max(1.0,baseline)
    distant=[score for candidate,score in zip(angles,scores) if abs(candidate-angle)>2]
    dominance=scores[index]/max(distant,default=1.0)
    evidence={"glyphs":len(xy),"projection_gain":round(gain,3),"peak_dominance":round(dominance,3),
              "median_glyph_height_px":round(typical/source_scale,2)}
    if abs(angle)<.75:
        return 0.0,{"deskew":"already_level",**evidence}
    if abs(angle)>=20 or gain<1.17 or dominance<1.06:
        return 0.0,{"deskew":"not_confident",**evidence}
    return angle,{"deskew":"accepted",**evidence}


def _rotate(image, angle, max_pixels, cv2, np, *, scale=1.0):
    h,w=image.shape[:2]
    matrix=cv2.getRotationMatrix2D(((w-1)/2,(h-1)/2),angle,scale)
    bounds=np.float64([[0,0,1],[w-1,0,1],[w-1,h-1,1],[0,h-1,1]])@matrix.T
    low=np.floor(bounds.min(axis=0))
    high=np.ceil(bounds.max(axis=0))
    new_w,new_h=(high-low+1).astype(int)
    _pixels((int(new_w),int(new_h)),max_pixels)
    matrix[:,2]-=low
    interpolation=cv2.INTER_CUBIC if scale>1 else cv2.INTER_LINEAR
    return cv2.warpAffine(image,matrix,(int(new_w),int(new_h)),flags=interpolation,
                          borderMode=cv2.BORDER_CONSTANT,borderValue=(255,255,255))


def prepare_scan(image: Image.Image, *, mode: str="auto", corners: list[list[float]]|None=None,
                 max_pixels: int=25_000_000) -> PreparedScan:
    """Return a new EXIF-oriented image and JSON-safe geometry metadata.

    Corners are normalized to the EXIF-oriented source, TL/TR/BR/BL. Positive
    rotation is counterclockwise. Automatic operations are deliberately
    conservative; insufficient evidence leaves that operation unapplied.
    """
    if mode not in ("auto","original","manual"):
        raise ExtractionError("Scan mode must be auto, original, or manual.")
    if corners is not None and mode!="manual":
        raise ExtractionError("Corners can only be supplied in manual scan mode.")
    _pixels(image.size,max_pixels)
    original_size=list(image.size)
    oriented=_oriented_rgb(image)
    metadata={"original_size":original_size,"oriented_size":list(oriented.size),
              "corrected_size":list(oriented.size),"method":"original","angle_degrees":0.0,
              "corners":None,"warnings":[],"quality":{}}
    if mode=="original":
        return PreparedScan(oriented,metadata)
    cv2,np=_deps()
    raster=np.asarray(oriented)
    width,height=oriented.size
    def normalize(points):
        return [[round(float(x)/max(width-1,1),6),round(float(y)/max(height-1,1),6)] for x,y in points]
    if mode=="manual":
        points=_manual_points(corners,width,height,np)
        result=_warp(raster,points,max_pixels,cv2,np)
        metadata.update(method="manual-perspective",corners=normalize(points),
                        corrected_size=[result.shape[1],result.shape[0]])
        return PreparedScan(Image.fromarray(result),metadata)
    gray=cv2.cvtColor(raster,cv2.COLOR_RGB2GRAY)
    points,quality=_detect(gray,cv2,np)
    metadata["quality"].update(quality)
    if points is not None:
        try:
            raster=_warp(raster,points,max_pixels,cv2,np)
        except ExtractionError:
            metadata["warnings"].append("Automatic perspective correction would exceed pixel limit; not applied.")
        else:
            metadata.update(method="auto-perspective",corners=normalize(points))
    else:
        metadata["warnings"].append("No confident complete page boundary; no automatic crop applied.")
    angle,quality=_skew(cv2.cvtColor(raster,cv2.COLOR_RGB2GRAY),cv2,np)
    metadata["quality"].update(quality)
    if angle:
        # Tiny printed glyphs lose detail when a second interpolation rotates
        # them at their original resolution. Combine bounded 2x enlargement and
        # deskew in one affine transform, rather than resampling twice.
        scale=2.0 if quality.get("median_glyph_height_px",16)<16 else 1.0
        try:
            try:
                raster=_rotate(raster,angle,max_pixels,cv2,np,scale=scale)
            except ExtractionError:
                if scale==1.0:
                    raise
                scale=1.0
                metadata["warnings"].append("Small-text enlargement exceeds pixel limit; using original-resolution deskew.")
                raster=_rotate(raster,angle,max_pixels,cv2,np)
        except ExtractionError:
            metadata["warnings"].append("Deskew would exceed pixel limit; rotation not applied.")
        else:
            metadata["angle_degrees"]=angle
            metadata["quality"]["deskew_scale"]=scale
            metadata["method"]="auto-perspective+deskew" if metadata["corners"] else "auto-deskew"
    elif quality.get("deskew") not in ("already_level",):
        metadata["warnings"].append("Insufficient reliable text alignment for automatic deskew.")
    metadata["corrected_size"]=[raster.shape[1],raster.shape[0]]
    return PreparedScan(Image.fromarray(raster.copy()),metadata)
