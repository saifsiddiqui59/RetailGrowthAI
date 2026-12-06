"""Commercial-safe face points for LatentSync 1.5 (replaces InsightFace).

LatentSync's upstream FaceDetector uses InsightFace models, whose pretrained
weights are licensed for non-commercial research only. LatentSync only needs a
face box and three points (left eyebrow centre, right eyebrow centre, nose
centre) to align the face, so we take them from MediaPipe Face Landmarker
(Apache 2.0 code and model) and return them in the slots of the 106-point
array that LatentSync reads.
"""
from __future__ import annotations

import numpy as np

# MediaPipe 478-point mesh indices. "Left" here means left in the image.
MP_BROW_IMAGE_LEFT = (70, 63, 105, 66, 107)
MP_BROW_IMAGE_RIGHT = (336, 296, 334, 293, 300)
MP_NOSE_CENTRE = (197, 195, 5)
# Slots of InsightFace landmark_2d_106 that LatentSync reads.
LS_BROW_LEFT = (43, 48, 49, 51, 50)
LS_BROW_RIGHT = (101, 102, 103, 104, 105)
LS_NOSE = (74, 77, 83, 86)


def points_to_106(mesh_xy: np.ndarray) -> np.ndarray:
    """Map a (478, 2) pixel mesh to a (106, 2) array LatentSync can use."""
    if mesh_xy.shape[0] < 468 or mesh_xy.shape[1] != 2:
        raise ValueError("Unexpected face mesh shape")
    out = np.zeros((106, 2), dtype=np.float64)
    out[list(LS_BROW_LEFT)] = mesh_xy[list(MP_BROW_IMAGE_LEFT)]
    out[list(LS_BROW_RIGHT)] = mesh_xy[list(MP_BROW_IMAGE_RIGHT)]
    out[list(LS_NOSE)] = np.mean(mesh_xy[list(MP_NOSE_CENTRE)], axis=0)
    return out


def box_from_mesh(mesh_xy: np.ndarray, width: int, height: int):
    x1, y1 = mesh_xy.min(axis=0)
    x2, y2 = mesh_xy.max(axis=0)
    return (max(0, int(x1)), max(0, int(y1)), min(width, int(x2)), min(height, int(y2)))


class MediaPipeFaceDetector:
    """Drop-in for latentsync.utils.face_detector.FaceDetector (CPU landmarks)."""

    def __init__(self, model_path: str, device: str = "cuda"):
        from mediapipe.tasks.python import BaseOptions, vision

        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=model_path),
            running_mode=vision.RunningMode.IMAGE, num_faces=1,
            min_face_detection_confidence=0.5)
        self._landmarker = vision.FaceLandmarker.create_from_options(options)

    def mesh(self, frame):
        """(478, 2) pixel mesh of the main face, or None."""
        import mediapipe as mp

        frame = np.ascontiguousarray(frame)
        h, w = frame.shape[:2]
        result = self._landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=frame))
        if not result.face_landmarks:
            return None
        return np.array([[p.x * w, p.y * h] for p in result.face_landmarks[0]], dtype=np.float64)

    def find_small_face(self, frame):
        """Full-body shots: the face is too small for the short-range detector,
        so look in overlapping tiles of the upper part of the frame."""
        h, w = frame.shape[:2]
        for frac in (0.5, 0.35):
            size = int(min(w, h) * frac)
            step = max(1, size // 3)
            for y in range(0, max(1, int(h * 0.7) - size + 1), step):
                for x in range(0, max(1, w - size + 1), step):
                    m = self.mesh(frame[y:y + size, x:x + size])
                    if m is not None:
                        return m + np.array([x, y], dtype=np.float64)
        return None

    def __call__(self, frame, threshold=0.5):
        frame = np.ascontiguousarray(frame)
        h, w = frame.shape[:2]
        mesh = self.mesh(frame)
        if mesh is None:
            return None, None
        x1, y1, x2, y2 = box_from_mesh(mesh, w, h)
        if x2 - x1 < 50 or y2 - y1 < 50:
            return None, None
        return (x1, y1, x2, y2), points_to_106(mesh)


def presenter_crop_box(mesh, width, height, *, face_widths=6.0, aspect=4 / 3, top=0.16):
    """A 3:4 mid-shot crop around the face: about six face-widths wide, the
    top of the face at ~16 % of the crop height, clamped inside the frame."""
    fx1, fy1 = mesh.min(axis=0)
    fx2, _ = mesh.max(axis=0)
    fw = fx2 - fx1
    cw = min(width, fw * face_widths)
    ch = min(height, cw * aspect)
    cw = ch / aspect
    cx = (fx1 + fx2) / 2
    x0 = int(round(min(max(0, cx - cw / 2), width - cw)))
    y0 = int(round(min(max(0, fy1 - top * ch), height - ch)))
    return x0, y0, int(round(cw)), int(round(ch))
