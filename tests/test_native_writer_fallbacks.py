import base64
import io

from lxml import etree
from PIL import Image

from figureclean.backends.native_cleanup import stretched_stroke_ids
from figureclean.backends.proof_geometry import SVG, XLINK, fold_image_masks


def png_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def test_mask_folding_allows_harmless_image_rendering_style():
    rgb = png_bytes(Image.new("RGBA", (2, 2), (10, 20, 30, 255)))
    gray = png_bytes(Image.new("L", (2, 2), 128))
    root = etree.fromstring(
        f"""<svg xmlns="{SVG}" xmlns:xlink="{XLINK}">
          <defs><mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="1" height="1">
            <image width="1" height="1" style="image-rendering:optimizeSpeed"
                   xlink:href="data:image/png;base64,{gray}"/>
          </mask></defs>
          <image id="img" width="1" height="1" mask="url(#m)"
                 xlink:href="data:image/png;base64,{rgb}"/>
        </svg>"""
    )
    changes = fold_image_masks(root)
    assert len(changes) == 1
    assert changes[0]["kind"] == "aligned_gray_mask_into_existing_raster_alpha"
    image = root.xpath('./svg:image[@id="img"]', namespaces={"svg": SVG})[0]
    assert image.get("mask") is None


def test_stretched_stroke_ids_ignore_uniform_transforms():
    root = etree.fromstring(
        f"""<svg xmlns="{SVG}">
          <g transform="matrix(2 0 0 2.001 0 0)">
            <path id="stretched" d="M0 0 L10 10" style="stroke:#000;fill:none"/>
          </g>
          <path id="uniform" transform="matrix(1.33333 0 0 -1.33333 0 0)"
                d="M0 0 L10 10" style="stroke:#000;fill:none"/>
          <path id="filled" d="M0 0 L10 10" style="fill:#000"/>
        </svg>"""
    )
    assert stretched_stroke_ids(root) == ["stretched"]
