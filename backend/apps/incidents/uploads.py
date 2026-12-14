import hashlib
import io
import warnings

from rest_framework.exceptions import APIException, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser

MAX_PHOTO = 2 * 1024 * 1024
MAX_BODY = 3 * 1024 * 1024


class TooLarge(APIException):
    status_code = 413
    default_code = "body_too_large"
    default_detail = "Incident request exceeds the 3 MiB body limit."


class BoundedJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        body = stream.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise TooLarge()
        return super().parse(io.BytesIO(body), media_type, parser_context)


class BoundedMultipartParser(MultiPartParser):
    def parse(self, stream, media_type=None, parser_context=None):
        body = stream.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise TooLarge()
        return super().parse(io.BytesIO(body), media_type, parser_context)


def validate_photo(upload):
    if upload is None:
        return None
    from PIL import Image, ImageOps, UnidentifiedImageError

    if upload.size > MAX_PHOTO:
        raise ValidationError({"photo": "Photo must be at most 2 MiB."})
    raw = upload.read(MAX_PHOTO + 1)
    if not raw or len(raw) > MAX_PHOTO:
        raise ValidationError({"photo": "Photo must contain 1 byte to 2 MiB."})
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                kind, dimensions = image.format, image.size
                if kind not in {"PNG", "JPEG"} or getattr(image, "n_frames", 1) != 1:
                    raise ValueError()
                width, height = dimensions
                if not (1 <= width <= 4096 and 1 <= height <= 4096) or width * height > 12_000_000:
                    raise ValueError()
                image.verify()
            mime = "image/png" if kind == "PNG" else "image/jpeg"
            if upload.content_type != mime:
                raise ValueError()
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
                oriented = ImageOps.exif_transpose(image)
                # Re-encode pixels in a clean image: strip EXIF, comments and other metadata.
                mode = (
                    "RGBA"
                    if kind == "PNG"
                    and ("A" in oriented.getbands() or "transparency" in oriented.info)
                    else "RGB"
                )
                pixels = oriented.convert(mode)
                clean = Image.new(mode, pixels.size)
                clean.paste(pixels)
                width, height = clean.size
                output = io.BytesIO()
                clean.save(output, format=kind)
                content = output.getvalue()
        if len(content) > MAX_PHOTO:
            raise ValueError()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombWarning,
        Image.DecompressionBombError,
    ):
        raise ValidationError(
            {
                "photo": (
                    "Use a single-frame PNG or JPEG, up to 4096 pixels per side "
                    "and 12 million pixels."
                )
            }
        ) from None
    return {
        "content": content,
        "content_type": mime,
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "width": width,
        "height": height,
    }
