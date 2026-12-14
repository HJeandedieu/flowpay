import re

from django.core.exceptions import ValidationError


def normalize_phone(value):
    """Accept Rwanda mobile numbers in local, international or 00 international form."""
    if not isinstance(value, str) or len(value) > 32:
        raise ValidationError("Enter a valid Rwandan mobile phone number.")
    phone = re.sub(r"[ ()-]", "", value.strip())
    if re.fullmatch(r"07[0-9]{8}", phone):
        phone = "+250" + phone[1:]
    elif re.fullmatch(r"002507[0-9]{8}", phone):
        phone = "+" + phone[2:]
    elif re.fullmatch(r"2507[0-9]{8}", phone):
        phone = "+" + phone
    if not re.fullmatch(r"\+2507[0-9]{8}", phone):
        raise ValidationError("Enter a valid Rwandan mobile phone number.")
    return phone
