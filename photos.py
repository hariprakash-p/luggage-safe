"""
photos.py - checks an uploaded photo and saves a safe copy of it.
"""

import secrets
from pathlib import Path

from PIL import Image, ImageOps

ALLOWED_FORMATS = ["JPEG", "PNG", "WEBP"]
LONGEST_SIDE = 1200   # pixels: clear enough to recognise a bag, small to load


def save_photo(uploaded_file, upload_folder):
    """Save the photo and return its new file name.
    Returns None if the file is not a real image."""
    try:
        # We never trust the file's name. Pillow looks inside the file, so a
        # text file renamed to "bag.jpg" fails here.
        picture = Image.open(uploaded_file.stream, formats=ALLOWED_FORMATS)
        picture = ImageOps.exif_transpose(picture)   # turn sideways photos upright
        picture = picture.convert("RGB")
        picture.thumbnail((LONGEST_SIDE, LONGEST_SIDE))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None

    # Saving a fresh JPEG also drops hidden details such as GPS location.
    file_name = secrets.token_hex(16) + ".jpg"
    picture.save(Path(upload_folder) / file_name, format="JPEG", quality=82)
    return file_name
