
from io import BytesIO
from PIL import Image, UnidentifiedImageError


def process_image(png_bytes: bytes) -> tuple[bytes, bytes]:
    """
    Takes PNG image bytes and returns:

    1. Full-size WebP image bytes.
    2. Thumbnail WebP image bytes (maximum 150x150).
    """

    if not png_bytes:
        raise ValueError("Empty image")

    try:
        with Image.open(BytesIO(png_bytes)) as img:

            # Verify the actual image format
            if img.format != "PNG":
                raise ValueError("Only PNG images are supported")

            # Load the image data
            img.load()

            # Convert image to RGB
            img = img.convert("RGB")

            # Generate full-size WebP
            full_io = BytesIO()

            img.save(
                full_io,
                format="WEBP",
                quality=85
            )

            full_bytes = full_io.getvalue()

            # Generate thumbnail
            thumb_img = img.copy()

            thumb_img.thumbnail(
                (150, 150),
                Image.Resampling.LANCZOS
            )

            thumb_io = BytesIO()

            thumb_img.save(
                thumb_io,
                format="WEBP",
                quality=75
            )

            thumb_bytes = thumb_io.getvalue()

        return full_bytes, thumb_bytes

    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError
    ) as exc:

        raise ValueError("Invalid or unsafe PNG image") from exc
