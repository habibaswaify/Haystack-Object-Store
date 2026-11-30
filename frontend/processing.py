# TODO: replace with Directory processor
import io

from PIL import Image

try:
    from processor import process_image as _external  
except ImportError:
    _external = None


def _builtin(png: bytes):
    img = Image.open(io.BytesIO(png))
    img.load()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if ("A" in img.getbands() or "transparency" in img.info) else "RGB")

    def encode(max_side, quality):
        im = img.copy()
        im.thumbnail((max_side, max_side))
        out = io.BytesIO()
        im.save(out, "WEBP", quality=quality, method=4)
        return out.getvalue()

    return encode(1600, 80), encode(128, 60)


def process_image(png: bytes):
    full, thumb = (_external or _builtin)(png)
    return full, thumb
