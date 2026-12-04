import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity


def compare_images(before, after):
    a, b = np.asarray(before.convert("RGB")), np.asarray(after.convert("RGB"))
    if a.shape != b.shape:
        return {"passed": False, "reason": "Rendered dimensions changed"}
    delta = np.abs(a.astype(np.int16) - b.astype(np.int16))
    changed = np.max(delta, axis=2) > 0
    ys, xs = np.where(changed)
    win = min(7, min(a.shape[:2]))
    if win % 2 == 0:
        win -= 1
    ssim = (
        float(structural_similarity(a, b, channel_axis=2, data_range=255, win_size=win))
        if win >= 3
        else float(not changed.any())
    )
    return dict(
        ssim=ssim,
        mae=float(delta.mean()),
        max_pixel_difference=int(delta.max()),
        changed_pixel_fraction=float(changed.mean()),
        significant_changed_pixel_fraction=float((np.max(delta, axis=2) > 3).mean()),
        difference_bbox=[int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)]
        if len(xs)
        else None,
    )


def difference_image(before, after):
    delta = np.abs(
        np.asarray(before.convert("RGB")).astype(float) - np.asarray(after.convert("RGB")).astype(float)
    )
    return Image.fromarray(np.clip(delta * 4, 0, 255).astype(np.uint8))
