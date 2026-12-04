import pymupdf as fitz
import numpy as np
from PIL import Image


def render_pdf(data, page=0, dpi=150, background="white", max_pixels=30_000_000):
    with fitz.open(stream=data, filetype="pdf") as doc:
        p = doc[page]
        if (p.rect.width * dpi / 72 + 1) * (p.rect.height * dpi / 72 + 1) > max_pixels:
            raise ValueError("Render pixel limit exceeded; reduce DPI or page size")
        if background == "white":
            pix = p.get_pixmap(dpi=dpi, alpha=False)
            return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        pix = p.get_pixmap(dpi=dpi, alpha=True)
        # MuPDF samples are premultiplied RGBA. Unpremultiply before Pillow compositing.
        rgba = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 4).copy()
        alpha = rgba[:, :, 3:4].astype(float)
        rgba[:, :, :3] = (
            np.clip(
                np.divide(
                    rgba[:, :, :3] * 255.0,
                    alpha,
                    out=np.zeros_like(rgba[:, :, :3], dtype=float),
                    where=alpha > 0,
                ),
                0,
                255,
            )
            .round()
            .astype(np.uint8)
        )
        image = Image.fromarray(rgba)
    if background == "transparent":
        return image
    if background == "checkerboard":
        yy, xx = np.indices((image.height, image.width))
        grid = np.where(((xx // 16 + yy // 16) % 2)[..., None], 210, 245)
        base = Image.fromarray(np.repeat(grid, 3, axis=2).astype(np.uint8)).convert("RGBA")
    else:
        base = Image.new("RGBA", image.size, "#b8b8b8" if background == "gray" else background)
    return Image.alpha_composite(base, image).convert("RGB")
