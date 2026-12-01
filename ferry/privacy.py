"""Mask phone numbers and email addresses before they reach a prompt or a trace.

The shape is kept (digits become 9) so the model can still see how a value is formatted.
"""
import re

EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(\.[\w\-]+)+")
PHONE = re.compile(r"(?<![\w/])\+?\(?\d[\d\s().\-]{5,}\d(?![\w/])")
DATE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")


def _mask_phone(match: re.Match) -> str:
    text = match.group(0)
    if DATE.match(text) or len(re.sub(r"\D", "", text)) < 7:
        return text
    return re.sub(r"\d", "9", text)


def mask_text(text: str) -> str:
    return PHONE.sub(_mask_phone, EMAIL.sub("name@domain.tld", text))


def mask(value):
    """Mask every string inside any JSON-like value."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {mask(k): mask(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask(v) for v in value]
    return value
