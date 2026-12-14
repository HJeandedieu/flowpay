import json

from rest_framework.exceptions import APIException, ParseError
from rest_framework.parsers import BaseParser

MAX_BODY = 16_384


class BodyTooLarge(APIException):
    status_code = 413
    default_code = "body_too_large"
    default_detail = "Body exceeds 16 KiB."


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("Non-finite JSON number")


def decode_json(raw):
    if len(raw) > MAX_BODY:
        raise BodyTooLarge()
    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=reject_constant
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ParseError("Invalid JSON body.") from exc


class StrictJSONParser(BaseParser):
    media_type = "application/json"

    def parse(self, stream, media_type=None, parser_context=None):
        return decode_json(stream.read(MAX_BODY + 1))
