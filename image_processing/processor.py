from io import BytesIO #A class that allows us to work with binary data in memory as if it were a file.
from PIL import Image #A Python library used for image manipulation.

def process_image(png_bytes: bytes) -> tuple[bytes, bytes]:
    """
    Takes raw PNG image bytes and converts them into:
    1. Full-size WebP image bytes
    2. Thumbnail WebP image bytes (150x150)
    """
    with Image.open(BytesIO(png_bytes)) as img:
        # Convert image to standard RGB mode
        img = img.convert("RGB")
        
        # 1. Generate Full Size WebP
        full_io = BytesIO()
        img.save(full_io, format="WEBP", quality=85)
        full_bytes = full_io.getvalue()
        
        # 2. Generate Thumbnail WebP
        thumb_img = img.copy()
        thumb_img.thumbnail((150, 150))
        thumb_io = BytesIO()
        thumb_img.save(thumb_io, format="WEBP", quality=75)
        thumb_bytes = thumb_io.getvalue()
        
    return full_bytes, thumb_bytes