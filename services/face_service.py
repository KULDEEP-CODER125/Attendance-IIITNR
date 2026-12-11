"""
AttendEase - Real Biometric Face Detection, Embedding & Verification Service
Uses OpenCV DNN models:
  - YuNet (face_detection_yunet_2023mar.onnx) for face detection & 5-point landmarks
  - SFace (face_recognition_sface_2021dec.onnx) for 128-D face embeddings & cosine matching

Security & Privacy:
  - Never matches by filename or naive pixel difference.
  - Enforces single-face visibility, lighting, sharpness, and positioning checks.
  - Performs anti-spoofing / liveness checks (multi-frame micro-motion, screen moiré FFT, contrast/texture).
  - Returns normalized numerical embeddings in memory for server-side encrypted storage only.
"""

import io
import math
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

MODEL_VERSION = "sface_2021dec_yunet_2023mar"
MODELS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "models")
YUNET_PATH = os.path.join(MODELS_DIR, "face_detection_yunet_2023mar.onnx")
SFACE_PATH = os.path.join(MODELS_DIR, "face_recognition_sface_2021dec.onnx")

# Configurable thresholds (experimentally calibrated on SFace cosine similarity)
DEFAULT_MATCH_THRESHOLD = float(os.environ.get("ATTENDEASE_FACE_THRESHOLD", "0.45"))
DETECTION_SCORE_THRESHOLD = float(os.environ.get("ATTENDEASE_DET_THRESHOLD", "0.60"))
REQUIRED_ENROLLMENT_FRAMES = int(os.environ.get("ATTENDEASE_ENROLL_FRAMES", "3"))

_model_lock = threading.Lock()
_recognizer_instance = None


def _get_detector(input_size: Tuple[int, int]) -> cv2.FaceDetectorYN:
    """Creates a YuNet detector configured for the given image dimensions (width, height)."""
    if not os.path.exists(YUNET_PATH):
        raise FileNotFoundError(
            f"YuNet model missing at {YUNET_PATH}. Please run model setup."
        )
    w, h = int(input_size[0]), int(input_size[1])
    return cv2.FaceDetectorYN.create(
        YUNET_PATH,
        "",
        (w, h),
        score_threshold=DETECTION_SCORE_THRESHOLD,
        nms_threshold=0.3,
        top_k=5000,
    )


def _get_recognizer() -> cv2.FaceRecognizerSF:
    """Returns a thread-safe singleton SFace recognizer instance."""
    global _recognizer_instance
    if _recognizer_instance is None:
        with _model_lock:
            if _recognizer_instance is None:
                if not os.path.exists(SFACE_PATH):
                    raise FileNotFoundError(
                        f"SFace model missing at {SFACE_PATH}. Please run model setup."
                    )
                _recognizer_instance = cv2.FaceRecognizerSF.create(SFACE_PATH, "")
    return _recognizer_instance


def _normalize_camera_bgr(arr: np.ndarray, max_dim: int = 1280) -> np.ndarray:
    """Ensures 3-channel BGR uint8 format and scales oversized mobile shots proportionally."""
    if arr.ndim == 2:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    elif arr.shape[2] == 4:
        arr = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
    h, w = arr.shape[:2]
    longest = max(h, w)
    if longest > max_dim:
        scale = max_dim / float(longest)
        arr = cv2.resize(arr, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)
    return arr


def load_image_bgr(image_input: Any) -> Optional[np.ndarray]:
    """
    Converts camera buffer, uploaded file, bytes, path, PIL.Image, or ndarray
    into an EXIF-oriented, proportionally sized OpenCV BGR uint8 image without
    corrupting stream pointers.
    """
    if image_input is None:
        return None
    try:
        if isinstance(image_input, np.ndarray):
            arr = image_input.copy()
            if arr.ndim == 2:
                return _normalize_camera_bgr(cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR))
            if arr.shape[2] == 4:
                return _normalize_camera_bgr(cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR))
            return _normalize_camera_bgr(arr)

        if isinstance(image_input, Image.Image):
            pil_img = ImageOps.exif_transpose(image_input).convert("RGB")
            return _normalize_camera_bgr(cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR))

        raw_bytes: Optional[bytes] = None
        if isinstance(image_input, str):
            if not os.path.exists(image_input):
                return None
            with open(image_input, "rb") as f:
                raw_bytes = f.read()
        elif isinstance(image_input, (bytes, bytearray)):
            raw_bytes = bytes(image_input)
        elif hasattr(image_input, "read"):
            pos = image_input.tell() if hasattr(image_input, "tell") else None
            if hasattr(image_input, "seek"):
                image_input.seek(0)
            raw_bytes = image_input.read()
            if pos is not None and hasattr(image_input, "seek"):
                image_input.seek(pos)

        if not raw_bytes:
            return None

        try:
            pil_norm = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes))).convert("RGB")
            return _normalize_camera_bgr(cv2.cvtColor(np.array(pil_norm), cv2.COLOR_RGB2BGR))
        except Exception:
            buf = np.frombuffer(raw_bytes, dtype=np.uint8)
            decoded = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            return _normalize_camera_bgr(decoded) if decoded is not None else None
    except Exception:
        return None


def enhance_low_light_face(image_bgr: np.ndarray) -> Tuple[np.ndarray, Dict[str, Any]]:
    """
    Automatically enhances dim indoor and unevenly lit facial frames before
    YuNet detection and SFace embedding extraction, while preserving normal lighting
    and rejecting pitch-dark unusable frames without hallucinating noise.
    Pipeline (CIELAB L-channel only, avoiding color/skin distortion):
      1. Detect pitch-dark unusable input (raw_mean_l < 6 and p95 < 16).
      2. Skip enhancement on already well-lit scenes.
      3. Apply edge-preserving bilateral denoising on dark L channel to suppress sensor noise.
      4. Apply highlight-preserving adaptive gamma boost + local CLAHE shadow equalization.
    """
    if image_bgr is None or image_bgr.size == 0:
        return image_bgr, {"mode": "invalid", "enhanced": False, "raw_mean_l": 0.0}

    lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)

    raw_mean_l = float(np.mean(l_ch))
    raw_p95_l = float(np.percentile(l_ch, 95))
    dark_ratio = float(np.mean(l_ch < 60))
    bright_ratio = float(np.mean(l_ch > 215))

    if raw_mean_l < 6.0 and raw_p95_l < 16.0:
        return image_bgr, {
            "mode": "unusable_dark",
            "enhanced": False,
            "raw_mean_l": round(raw_mean_l, 2),
            "raw_p95_l": round(raw_p95_l, 2),
        }

    # Normal lighting: leave crisp original brightness untouched
    if raw_mean_l >= 95.0 and dark_ratio < 0.30:
        return image_bgr, {
            "mode": "normal",
            "enhanced": False,
            "raw_mean_l": round(raw_mean_l, 2),
            "post_mean_l": round(raw_mean_l, 2),
        }

    l_work = l_ch.copy()
    is_dim = raw_mean_l < 85.0
    if is_dim:
        # Mild edge-preserving denoising before luminance stretch prevents amplifying grain
        l_work = cv2.bilateralFilter(l_work, d=5, sigmaColor=20, sigmaSpace=20)
        l_norm = l_work.astype(np.float32) / 255.0
        gamma = max(0.45, min(0.90, math.log(0.46) / math.log(max(raw_mean_l / 255.0, 0.08))))
        l_gamma = np.power(np.clip(l_norm, 0.0, 1.0), gamma)
        # Highlight-preserving blend so already-bright lamps/windows don't overexpose
        shadow_weight = 1.0 - 0.55 * (l_norm ** 2)
        l_blended = l_norm * (1.0 - shadow_weight) + l_gamma * shadow_weight
        l_work = np.clip(l_blended * 255.0, 0, 245).astype(np.uint8)

    clip_limit = 2.2 if (is_dim and bright_ratio < 0.12) else 1.8
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(8, 8))
    l_enh = clahe.apply(l_work)
    # Guard against overexposure on bright highlights
    l_enh = np.minimum(l_enh, 246).astype(np.uint8)

    enhanced_bgr = cv2.cvtColor(cv2.merge([l_enh, a_ch, b_ch]), cv2.COLOR_LAB2BGR)
    mode = "low_light_enhanced" if is_dim else "uneven_shadow_enhanced"
    return enhanced_bgr, {
        "mode": mode,
        "enhanced": True,
        "raw_mean_l": round(raw_mean_l, 2),
        "post_mean_l": round(float(np.mean(l_enh)), 2),
    }


def detect_faces(image_bgr: np.ndarray, auto_enhance: bool = True) -> List[Dict[str, Any]]:
    """
    Detects faces and 5 facial landmarks using OpenCV YuNet.
    If no face is found on dim input and `auto_enhance=True`, retries cleanly on
    luminance-enhanced output (unless input is pitch-black unusable).
    Returns list of dicts containing raw YuNet row, bbox (x,y,w,h), score, and landmarks.
    """
    if image_bgr is None or image_bgr.size == 0:
        return []

    h, w = image_bgr.shape[:2]
    if w < 64 or h < 64:
        return []

    detector = _get_detector((w, h))
    _, raw_faces = detector.detect(image_bgr)
    if (raw_faces is None or len(raw_faces) == 0) and auto_enhance:
        enh_bgr, light_info = enhance_low_light_face(image_bgr)
        if light_info.get("enhanced"):
            _, raw_faces = detector.detect(enh_bgr)
    if raw_faces is None or len(raw_faces) == 0:
        return []

    results = []
    for row in raw_faces:
        bx, by, bw, bh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
        # Filter tiny spurious detections (< 5% of frame width)
        if bw < max(24.0, w * 0.05) or bh < max(24.0, h * 0.05):
            continue
        results.append({
            "raw": row.copy(),
            "bbox": (int(round(bx)), int(round(by)), int(round(bw)), int(round(bh))),
            "score": float(row[14]),
            "landmarks": {
                "right_eye": (float(row[4]), float(row[5])),
                "left_eye": (float(row[6]), float(row[7])),
                "nose": (float(row[8]), float(row[9])),
                "mouth_right": (float(row[10]), float(row[11])),
                "mouth_left": (float(row[12]), float(row[13])),
            },
        })
    return results


def assess_face_quality(
    image_bgr: np.ndarray,
    detection: Dict[str, Any],
    require_centered: bool = True,
    raw_bgr: Optional[np.ndarray] = None,
    lighting_info: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, Dict[str, float], str]:
    """
    Validates face visibility, positioning inside frame guide, lighting, sharpness,
    and frontal alignment using YuNet bounding box & 5-point landmarks.
    """
    h, w = image_bgr.shape[:2]
    if w < 120 or h < 120:
        return False, {}, "Camera resolution too low. Minimum 120x120 required."

    bx, by, bw, bh = detection["bbox"]
    score = detection["score"]
    lm = detection["landmarks"]

    # Clamp ROI within frame
    x1 = max(0, bx)
    y1 = max(0, by)
    x2 = min(w, bx + bw)
    y2 = min(h, by + bh)
    if (x2 - x1) < 30 or (y2 - y1) < 30:
        return False, {}, "Face region clipped at frame edge. Center your face in the guide."

    # Guard raw ROI against utterly pitch-dark shadows even when background is slightly lit
    if raw_bgr is not None and raw_bgr.shape[:2] == image_bgr.shape[:2]:
        raw_gray_roi = cv2.cvtColor(raw_bgr[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
        if float(np.mean(raw_gray_roi)) < 8.5 and float(np.percentile(raw_gray_roi, 95)) < 22.0:
            return False, {"raw_brightness": float(np.mean(raw_gray_roi))}, "Face is too dark for reliable recognition. Move toward better light and capture again."

    face_roi = image_bgr[y1:y2, x1:x2]
    gray_roi = cv2.cvtColor(face_roi, cv2.COLOR_BGR2GRAY)

    # 1. Brightness & exposure check on face ROI (post safe enhancement if dim)
    mean_brightness = float(np.mean(gray_roi))
    contrast_std = float(np.std(gray_roi))
    if mean_brightness < 30.0:
        return False, {"brightness": mean_brightness}, "Insufficient lighting on your face. Move toward a light source and capture again."
    if mean_brightness > 238.0:
        return False, {"brightness": mean_brightness}, "Image is overexposed. Avoid harsh backlight."
    if contrast_std < 11.5:
        return False, {"contrast": contrast_std}, "Face details are washed out or unclear. Improve lighting and capture again."

    # 2. Scale-invariant sharpness / blur check across desktop, iPhone & Android resolutions
    roi_std = cv2.resize(gray_roi, (160, 160), interpolation=cv2.INTER_AREA)
    lap_var = float(cv2.Laplacian(roi_std, cv2.CV_64F).var())
    smooth_lap = float(cv2.Laplacian(cv2.GaussianBlur(roi_std, (3, 3), 0.7), cv2.CV_64F).var())
    if lap_var < 16.0 or smooth_lap < 4.0:
        return False, {"sharpness": lap_var, "smooth_sharpness": smooth_lap}, "Image is too blurry for reliable recognition. Hold steady in clearer lighting and capture again."

    # 3. Face size relative to viewport
    area_ratio = (bw * bh) / float(w * h)
    if area_ratio < 0.035:
        return False, {"area_ratio": area_ratio}, "Face is too far from camera. Move closer so your face fills the guide."
    if area_ratio > 0.78:
        return False, {"area_ratio": area_ratio}, "Face is too close. Step back slightly so your full face fits inside the guide."

    # 4. Positioning inside center guide (oval/rectangular guide covers central 65% area)
    cx = (bx + bw / 2.0) / float(w)
    cy = (by + bh / 2.0) / float(h)
    if require_centered and (abs(cx - 0.5) > 0.28 or abs(cy - 0.5) > 0.28):
        return False, {"cx": cx, "cy": cy}, "Please center your face inside the oval guide."

    # 5. Frontal pose & visibility check from 5 landmarks
    re_x, re_y = lm["right_eye"]
    le_x, le_y = lm["left_eye"]
    nx, ny = lm["nose"]
    eye_dist = math.hypot(le_x - re_x, le_y - re_y)
    if eye_dist < max(12.0, bw * 0.18):
        return False, {}, "Look directly at the camera with both eyes clearly visible."

    roll_deg = abs(math.degrees(math.atan2(le_y - re_y, le_x - re_x)))
    if roll_deg > 22.0:
        return False, {"roll_deg": roll_deg}, "Please keep your head upright and level."

    # Ensure nose is horizontally reasonable relative to eyes (avoid extreme side profiles)
    eye_mid_x = (re_x + le_x) / 2.0
    if abs(nx - eye_mid_x) > eye_dist * 0.65:
        return False, {}, "Face is turned too far sideways. Look directly at the camera."

    metrics = {
        "detection_score": round(score, 4),
        "brightness": round(mean_brightness, 2),
        "sharpness": round(lap_var, 2),
        "area_ratio": round(area_ratio, 4),
        "roll_deg": round(roll_deg, 2),
    }
    return True, metrics, "Face quality and positioning verified."


def extract_face_embedding(image_bgr: np.ndarray, detection: Dict[str, Any]) -> np.ndarray:
    """
    Aligns and crops the detected face using YuNet 5-point landmarks and computes
    a L2-normalized 128-D numerical embedding vector using SFace.
    """
    recognizer = _get_recognizer()
    aligned = recognizer.alignCrop(image_bgr, detection["raw"])
    feat = recognizer.feature(aligned)
    vec = np.asarray(feat, dtype=np.float32).flatten()
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec = vec / norm
    return vec


def compute_cosine_similarity(emb_a: np.ndarray, emb_b: np.ndarray) -> float:
    """
    Computes cosine similarity between two 128-D L2-normalized face embeddings.
    Uses OpenCV SFace FR_COSINE metric (equivalent to dot product of unit vectors).
    """
    recognizer = _get_recognizer()
    a = np.asarray(emb_a, dtype=np.float32).reshape(1, -1)
    b = np.asarray(emb_b, dtype=np.float32).reshape(1, -1)
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0 or nb == 0:
        return 0.0
    a = a / na
    b = b / nb
    return float(recognizer.match(a, b, cv2.FaceRecognizerSF_FR_COSINE))


def check_liveness_antispoof(
    frames_bgr: List[np.ndarray],
    detections: List[Dict[str, Any]],
    raw_frames_bgr: Optional[List[np.ndarray]] = None,
) -> Tuple[bool, float, str]:
    """
    Performs anti-spoofing / liveness checks to reduce photo or screen-replay attacks:
      1. Specular glare saturation & screen moire FFT checks run against RAW camera
         frames when supplied so low-light enhancement never masks spoof artifacts.
      2. Texture richness check runs on enhanced ROI while blocking flat spoofs.
      3. Multi-frame micro-motion & landmark variation check rejects identical static replays.
    Returns (passed: bool, liveness_score: float [0..1], message: str).
    """
    if not frames_bgr or not detections:
        return False, 0.0, "No valid frames for liveness verification."

    raw_list = raw_frames_bgr if (raw_frames_bgr and len(raw_frames_bgr) == len(frames_bgr)) else frames_bgr
    primary = frames_bgr[0]
    raw_primary = raw_list[0]
    det = detections[0]
    h, w = primary.shape[:2]
    bx, by, bw, bh = det["bbox"]
    x1, y1 = max(0, bx), max(0, by)
    x2, y2 = min(w, bx + bw), min(h, by + bh)
    roi = primary[y1:y2, x1:x2]
    raw_roi = raw_primary[y1:y2, x1:x2]
    if roi.size == 0 or raw_roi.size == 0:
        return False, 0.0, "Invalid face region for liveness check."

    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    raw_gray = cv2.cvtColor(raw_roi, cv2.COLOR_BGR2GRAY)

    # 1. Specular glare / screen reflection check on raw ROI
    glare_ratio = float(np.mean(raw_gray >= 252))
    if glare_ratio > 0.18:
        return False, 0.22, "High screen glare or reflection detected. Present your live face without a screen."

    # 2. High-frequency periodic grid / moire artifact check via FFT spectrum on raw ROI
    raw_resized = cv2.resize(raw_gray, (128, 128)).astype(np.float32)
    f = np.fft.fft2(raw_resized)
    fshift = np.fft.fftshift(f)
    mag = np.log1p(np.abs(fshift))
    cy, cx = 64, 64
    y_idx, x_idx = np.ogrid[:128, :128]
    dist = np.sqrt((x_idx - cx) ** 2 + (y_idx - cy) ** 2)
    mid_band = float(np.mean(mag[(dist >= 8) & (dist <= 32)]))
    outer_high = float(np.mean(mag[dist >= 46]))
    hf_ratio = outer_high / (mid_band + 1e-6)
    if hf_ratio > 0.92:
        return False, 0.30, "Screen moire pattern suspected. Please use a live camera feed directly."

    # 3. Local texture richness on normalized ROI (blocks flat drawings/masks)
    resized = cv2.resize(gray, (128, 128)).astype(np.float32)
    gx = cv2.Sobel(resized, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(resized, cv2.CV_32F, 0, 1, ksize=3)
    grad_mag = np.sqrt(gx * gx + gy * gy)
    grad_std = float(np.std(grad_mag))
    if grad_std < 8.0:
        return False, 0.25, "Flat low-texture face detected (possible spoof image)."

    # 4. Multi-frame micro-motion & liveness check when 2+ frames are captured
    motion_score = 0.85
    if len(frames_bgr) >= 2 and len(detections) >= 2:
        f0 = cv2.resize(cv2.cvtColor(frames_bgr[0], cv2.COLOR_BGR2GRAY), (160, 120)).astype(np.float32)
        f1 = cv2.resize(cv2.cvtColor(frames_bgr[-1], cv2.COLOR_BGR2GRAY), (160, 120)).astype(np.float32)
        pixel_diff = float(np.mean(np.abs(f1 - f0)))

        rf0 = cv2.resize(cv2.cvtColor(raw_list[0], cv2.COLOR_BGR2GRAY), (160, 120)).astype(np.float32)
        rf1 = cv2.resize(cv2.cvtColor(raw_list[-1], cv2.COLOR_BGR2GRAY), (160, 120)).astype(np.float32)
        raw_pixel_diff = float(np.mean(np.abs(rf1 - rf0)))

        lm0 = detections[0]["landmarks"]
        lm1 = detections[-1]["landmarks"]
        lm_shift = (
            math.hypot(lm1["nose"][0] - lm0["nose"][0], lm1["nose"][1] - lm0["nose"][1])
            + math.hypot(lm1["right_eye"][0] - lm0["right_eye"][0], lm1["right_eye"][1] - lm0["right_eye"][1])
        ) / 2.0

        # Exact identical frame (replay / static image injected twice)
        if (pixel_diff < 0.20 or raw_pixel_diff < 0.05) and lm_shift < 0.15:
            return False, 0.15, "Static image replay detected. Subtle live movement between frames is required."

        # Completely swapped person/scene between frames
        if pixel_diff > 70.0 and raw_pixel_diff > 65.0:
            return False, 0.20, "Excessive scene jump between liveness frames. Keep yourself in frame."

        motion_score = min(1.0, 0.72 + min(0.28, max(pixel_diff, lm_shift * 2.5) / 30.0))

    # Combine normalized score
    texture_component = min(1.0, grad_std / 35.0)
    moire_component = max(0.0, min(1.0, (0.92 - hf_ratio) / 0.35))
    liveness_score = round(0.45 * motion_score + 0.30 * texture_component + 0.25 * moire_component, 4)

    if liveness_score < 0.42:
        return False, liveness_score, "Liveness check inconclusive. Ensure clear live camera capture."

    return True, liveness_score, "Liveness and anti-spoofing checks passed."


def draw_face_guide_overlay(
    image_bgr: np.ndarray,
    detection: Optional[Dict[str, Any]] = None,
    status_label: str = "FACE BIOMETRIC SCAN",
    passed: bool = True,
) -> Image.Image:
    """
    Draws an elevated botanical HUD overlay with guide framing, bounding brackets,
    and 5 facial landmark points on a copy of the frame for visual feedback.
    """
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb)
    draw = ImageDraw.Draw(pil_img)
    w, h = pil_img.size

    accent = (46, 125, 50) if passed else (220, 38, 38)
    guide_color = (167, 204, 162) if passed else (248, 113, 113)

    # Center oval positioning guide
    gx1, gy1 = int(w * 0.25), int(h * 0.12)
    gx2, gy2 = int(w * 0.75), int(h * 0.88)
    draw.ellipse([(gx1, gy1), (gx2, gy2)], outline=guide_color, width=2)

    if detection is not None:
        bx, by, bw, bh = detection["bbox"]
        x1, y1 = max(2, bx), max(28, by)
        x2, y2 = min(w - 2, bx + bw), min(h - 2, by + bh)
        blen = max(12, int(bw * 0.22))

        draw.line([(x1, y1), (x1 + blen, y1)], fill=accent, width=3)
        draw.line([(x1, y1), (x1, y1 + blen)], fill=accent, width=3)
        draw.line([(x2, y1), (x2 - blen, y1)], fill=accent, width=3)
        draw.line([(x2, y1), (x2, y1 + blen)], fill=accent, width=3)
        draw.line([(x1, y2), (x1 + blen, y2)], fill=accent, width=3)
        draw.line([(x1, y2), (x1, y2 - blen)], fill=accent, width=3)
        draw.line([(x2, y2), (x2 - blen, y2)], fill=accent, width=3)
        draw.line([(x2, y2), (x2, y2 - blen)], fill=accent, width=3)

        # Draw 5 landmarks
        for _, (lx, ly) in detection["landmarks"].items():
            r = 3
            draw.ellipse([(lx - r, ly - r), (lx + r, ly + r)], fill=(126, 217, 134))

        banner_w = min(w - x1 - 4, max(200, len(status_label) * 7 + 16))
        draw.rectangle([(x1, max(0, y1 - 24)), (x1 + banner_w, y1)], fill=(30, 56, 43))
        draw.text((x1 + 8, max(2, y1 - 19)), status_label, fill=(226, 237, 224))
    else:
        draw.rectangle([(10, 10), (min(w - 10, 260), 34)], fill=(30, 56, 43))
        draw.text((18, 16), status_label, fill=(254, 226, 226) if not passed else (226, 237, 224))

    return pil_img


def validate_enrollment_frame(
    image_input: Any,
    require_centered: bool = True,
) -> Dict[str, Any]:
    """
    Validates one candidate enrollment frame:
      - Ensures camera frame is readable (EXIF-normalized for mobile captures)
      - Rejects pitch-dark unusable frames before enhancement
      - Enhances dim/uneven indoor lighting cleanly while preserving features
      - Detects faces via YuNet and enforces count == 1
      - Checks brightness, sharpness, sizing, centering, frontal alignment
      - Extracts normalized 128-D SFace embedding
    """
    raw_bgr = load_image_bgr(image_input)
    if raw_bgr is None:
        return {
            "ok": False,
            "error_code": "INVALID_IMAGE",
            "message": "Unable to read camera frame. Please check camera permissions and retry.",
            "face_count": 0,
            "embedding": None,
            "annotated_image": None,
        }

    work_bgr, light_info = enhance_low_light_face(raw_bgr)
    if light_info.get("mode") == "unusable_dark":
        return {
            "ok": False,
            "error_code": "POOR_LIGHTING",
            "message": "Image is too dark for reliable face recognition. Please move to better lighting and capture again.",
            "face_count": 0,
            "metrics": {"raw_brightness": light_info.get("raw_mean_l", 0.0)},
            "embedding": None,
            "annotated_image": draw_face_guide_overlay(raw_bgr, None, "TOO DARK - ADD LIGHT", passed=False),
        }

    faces = detect_faces(work_bgr, auto_enhance=False)
    face_count = len(faces)

    if face_count == 0:
        return {
            "ok": False,
            "error_code": "NO_FACE",
            "message": "No face detected. Position your face clearly inside the guide with better lighting and capture again.",
            "face_count": 0,
            "embedding": None,
            "annotated_image": draw_face_guide_overlay(work_bgr, None, "NO FACE DETECTED", passed=False),
        }

    if face_count > 1:
        return {
            "ok": False,
            "error_code": "MULTIPLE_FACES",
            "message": f"Multiple faces detected ({face_count}). Only one student may be in the frame.",
            "face_count": face_count,
            "embedding": None,
            "annotated_image": draw_face_guide_overlay(work_bgr, faces[0], f"{face_count} FACES DETECTED", passed=False),
        }

    det = faces[0]
    q_ok, metrics, q_msg = assess_face_quality(
        work_bgr, det, require_centered=require_centered, raw_bgr=raw_bgr, lighting_info=light_info
    )
    if not q_ok:
        return {
            "ok": False,
            "error_code": "QUALITY_FAILED",
            "message": q_msg,
            "face_count": 1,
            "metrics": metrics,
            "embedding": None,
            "annotated_image": draw_face_guide_overlay(work_bgr, det, "ADJUST POSITION / LIGHT", passed=False),
        }

    # Single-frame anti-spoof check (uses raw_bgr for glare/moire alongside work_bgr)
    live_ok, live_score, live_msg = check_liveness_antispoof([work_bgr], [det], raw_frames_bgr=[raw_bgr])
    if not live_ok:
        return {
            "ok": False,
            "error_code": "SPOOF_SUSPECTED",
            "message": live_msg,
            "face_count": 1,
            "metrics": metrics,
            "liveness_score": live_score,
            "embedding": None,
            "annotated_image": draw_face_guide_overlay(work_bgr, det, "LIVENESS CHECK FAILED", passed=False),
        }

    metrics["lighting_mode"] = light_info.get("mode", "normal")
    embedding = extract_face_embedding(work_bgr, det)
    return {
        "ok": True,
        "error_code": None,
        "message": "Suitable face frame captured.",
        "face_count": 1,
        "metrics": metrics,
        "liveness_score": live_score,
        "embedding": embedding,
        "bgr": work_bgr,
        "raw_bgr": raw_bgr,
        "detection": det,
        "annotated_image": draw_face_guide_overlay(work_bgr, det, f"FRAME OK (SCORE {det['score']:.2f})", passed=True),
    }


def build_enrollment_template(
    frame_results: List[Dict[str, Any]],
    min_frames: int = REQUIRED_ENROLLMENT_FRAMES,
    intra_consistency_threshold: float = 0.40,
) -> Tuple[bool, Optional[np.ndarray], float, str]:
    """
    Combines multiple validated enrollment frames into one L2-normalized
    128-D face template embedding, verifying all frames belong to the same person.
    """
    valid_frames = [r for r in frame_results if r.get("ok") and r.get("embedding") is not None]
    if len(valid_frames) < min_frames:
        return (
            False,
            None,
            0.0,
            f"At least {min_frames} suitable face frames are required (currently {len(valid_frames)}).",
        )

    # Multi-frame anti-spoof check if original BGR frames & detections are present
    bgrs = [r["bgr"] for r in valid_frames if "bgr" in r and "detection" in r]
    raw_bgrs = [r.get("raw_bgr", r["bgr"]) for r in valid_frames if "bgr" in r and "detection" in r]
    dets = [r["detection"] for r in valid_frames if "bgr" in r and "detection" in r]
    if len(bgrs) >= 2:
        live_ok, live_score, live_msg = check_liveness_antispoof(bgrs, dets, raw_frames_bgr=raw_bgrs)
        if not live_ok:
            return False, None, live_score, live_msg

    embeddings = [np.asarray(r["embedding"], dtype=np.float32) for r in valid_frames]

    # Verify intra-subject consistency across captured frames
    pairwise_sims = []
    for i in range(len(embeddings)):
        for j in range(i + 1, len(embeddings)):
            sim = compute_cosine_similarity(embeddings[i], embeddings[j])
            pairwise_sims.append(sim)
            if sim < intra_consistency_threshold:
                return (
                    False,
                    None,
                    sim,
                    "Captured enrollment frames do not appear to be the same person. Please restart face capture.",
                )

    template = np.mean(np.stack(embeddings, axis=0), axis=0).astype(np.float32)
    norm = float(np.linalg.norm(template))
    if norm == 0:
        return False, None, 0.0, "Failed to compute valid biometric template."
    template = template / norm

    avg_consistency = float(np.mean(pairwise_sims)) if pairwise_sims else 1.0
    return True, template, round(avg_consistency, 4), "Face template created from verified multi-frame samples."


def verify_live_face(
    probe_inputs: Any,
    stored_embedding: np.ndarray,
    threshold: float = DEFAULT_MATCH_THRESHOLD,
    require_centered: bool = True,
) -> Dict[str, Any]:
    """
    Server-side biometric verification against a student's stored face embedding.
    Accepts either a single frame or a list of live frames (multi-frame recommended for liveness).

    Returns dict with:
      matched (bool), similarity (float), threshold (float),
      liveness_passed (bool), liveness_score (float),
      face_count (int), error_code (str|None), message (str), annotated_image (PIL.Image|None)
    """
    if stored_embedding is None:
        return {
            "matched": False,
            "similarity": 0.0,
            "threshold": threshold,
            "liveness_passed": False,
            "liveness_score": 0.0,
            "face_count": 0,
            "error_code": "NOT_ENROLLED",
            "message": "No enrolled face profile found. Please complete Face Enrollment first.",
            "annotated_image": None,
        }

    if probe_inputs is None:
        probe_list = []
    elif not isinstance(probe_inputs, list):
        probe_list = [probe_inputs]
    else:
        probe_list = [p for p in probe_inputs if p is not None]

    if not probe_list:
        return {
            "matched": False,
            "similarity": 0.0,
            "threshold": threshold,
            "liveness_passed": False,
            "liveness_score": 0.0,
            "face_count": 0,
            "error_code": "CAMERA_UNAVAILABLE",
            "message": "No camera frame received. Camera permission may be denied or unavailable.",
            "annotated_image": None,
        }

    bgrs = []
    raw_bgrs = []
    dets = []
    probe_embeddings = []

    for frame_in in probe_list:
        raw_bgr = load_image_bgr(frame_in)
        if raw_bgr is None:
            return {
                "matched": False,
                "similarity": 0.0,
                "threshold": threshold,
                "liveness_passed": False,
                "liveness_score": 0.0,
                "face_count": 0,
                "error_code": "INVALID_IMAGE",
                "message": "Could not decode camera frame.",
                "annotated_image": None,
            }

        work_bgr, light_info = enhance_low_light_face(raw_bgr)
        if light_info.get("mode") == "unusable_dark":
            return {
                "matched": False,
                "similarity": 0.0,
                "threshold": threshold,
                "liveness_passed": False,
                "liveness_score": 0.0,
                "face_count": 0,
                "error_code": "POOR_LIGHTING",
                "message": "Image is too dark for reliable recognition. Please improve lighting and capture again.",
                "annotated_image": draw_face_guide_overlay(raw_bgr, None, "TOO DARK - ADD LIGHT", passed=False),
            }

        faces = detect_faces(work_bgr, auto_enhance=False)
        if len(faces) == 0:
            return {
                "matched": False,
                "similarity": 0.0,
                "threshold": threshold,
                "liveness_passed": False,
                "liveness_score": 0.0,
                "face_count": 0,
                "error_code": "NO_FACE",
                "message": "No face detected in camera frame. Move into clearer lighting and look directly at the camera.",
                "annotated_image": draw_face_guide_overlay(work_bgr, None, "NO FACE DETECTED", passed=False),
            }
        if len(faces) > 1:
            return {
                "matched": False,
                "similarity": 0.0,
                "threshold": threshold,
                "liveness_passed": False,
                "liveness_score": 0.0,
                "face_count": len(faces),
                "error_code": "MULTIPLE_FACES",
                "message": f"Multiple faces detected ({len(faces)}). Only the authenticated student should appear.",
                "annotated_image": draw_face_guide_overlay(work_bgr, faces[0], f"{len(faces)} FACES DETECTED", passed=False),
            }

        det = faces[0]
        q_ok, _, q_msg = assess_face_quality(
            work_bgr, det, require_centered=require_centered, raw_bgr=raw_bgr, lighting_info=light_info
        )
        if not q_ok:
            return {
                "matched": False,
                "similarity": 0.0,
                "threshold": threshold,
                "liveness_passed": False,
                "liveness_score": 0.0,
                "face_count": 1,
                "error_code": "QUALITY_FAILED",
                "message": q_msg,
                "annotated_image": draw_face_guide_overlay(work_bgr, det, "QUALITY CHECK FAILED", passed=False),
            }

        bgrs.append(work_bgr)
        raw_bgrs.append(raw_bgr)
        dets.append(det)
        probe_embeddings.append(extract_face_embedding(work_bgr, det))

    # Anti-spoofing / liveness check (preserving raw frame glare, moire, and motion verification)
    live_ok, live_score, live_msg = check_liveness_antispoof(bgrs, dets, raw_frames_bgr=raw_bgrs)
    if not live_ok:
        return {
            "matched": False,
            "similarity": 0.0,
            "threshold": threshold,
            "liveness_passed": False,
            "liveness_score": live_score,
            "face_count": 1,
            "error_code": "LIVENESS_FAILED",
            "message": live_msg,
            "annotated_image": draw_face_guide_overlay(bgrs[-1], dets[-1], "SPOOF / LIVENESS REJECTED", passed=False),
        }

    # Combine probe embeddings if multi-frame
    probe_template = np.mean(np.stack(probe_embeddings, axis=0), axis=0).astype(np.float32)
    norm = float(np.linalg.norm(probe_template))
    if norm > 0:
        probe_template = probe_template / norm

    similarity = compute_cosine_similarity(probe_template, stored_embedding)
    matched = similarity >= threshold

    if matched:
        overlay = draw_face_guide_overlay(
            bgrs[-1],
            dets[-1],
            f"VERIFIED SIM={similarity:.3f}",
            passed=True,
        )
        msg = f"Face matched successfully (cosine similarity {similarity:.3f} >= {threshold:.2f})."
    else:
        overlay = draw_face_guide_overlay(
            bgrs[-1],
            dets[-1],
            f"MISMATCH SIM={similarity:.3f}",
            passed=False,
        )
        msg = "Face Verification Failed. Please Try Again."

    return {
        "matched": bool(matched),
        "similarity": round(float(similarity), 4),
        "threshold": float(threshold),
        "liveness_passed": True,
        "liveness_score": float(live_score),
        "face_count": 1,
        "error_code": None if matched else "FACE_MISMATCH",
        "message": msg,
        "annotated_image": overlay,
    }
