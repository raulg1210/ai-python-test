"""Teléfonos: reconocerlos en cualquier formato y unificarlos."""
import re

import phonenumbers

_PHONE_CHARS = re.compile(r"\+?[\d\s().-]+|\([\s+\d]+\)[\d\s().-]+")


def find_phones(text: str, region: str) -> list[phonenumbers.PhoneNumberMatch]:
    return list(phonenumbers.PhoneNumberMatcher(text, region, leniency=phonenumbers.Leniency.POSSIBLE))


def has_prefix(raw: str) -> bool:
    return raw.lstrip("( ").startswith(("+", "00"))


def to_e164(number: phonenumbers.PhoneNumber) -> str:
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def parse_phone(raw: str, region: str) -> phonenumbers.PhoneNumber | None:
    raw = raw.strip()
    if not _PHONE_CHARS.fullmatch(raw):
        return None
    try:
        number = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException:
        return None
    return number if phonenumbers.is_possible_number(number) else None


def normalize_phone(raw: str, region: str) -> str | None:
    number = parse_phone(raw, region)
    return to_e164(number) if number else None


def prepare_text_for_ai(text: str, region: str) -> str:
    """Reescribe los teléfonos en un formato que el motor de IA reconoce."""
    # De derecha a izquierda para que las posiciones anteriores sigan siendo válidas.
    for match in reversed(find_phones(text, region)):
        national = phonenumbers.national_significant_number(match.number)
        prefix = f"+{match.number.country_code} " if has_prefix(match.raw_string) else ""
        text = text[: match.start] + prefix + national + text[match.end :]
    return text
