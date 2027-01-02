"""Convierte la respuesta libre de la IA en una notificación válida, o la rechaza."""
import re
from dataclasses import dataclass

import json_repair
import phonenumbers

from domain.phones import find_phones, has_prefix, parse_phone, to_e164

# La condición inicial evita reintentar desde mitad de una palabra, que haría la búsqueda O(n²).
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_ALIASES = {
    "to": ("to", "recipient", "destination"),
    "message": ("message", "body", "text"),
    "type": ("type", "channel", "method"),
}


@dataclass(frozen=True)
class Notification:
    to: str
    message: str
    type: str


class InvalidAIResponse(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def parse_ai_response(content: str, user_input: str, region: str) -> Notification:
    fields = _unify_names(_read_json(content))
    to, channel = _resolve_destination(fields.get("to"), user_input, region)
    return Notification(to=to, message=_read_message(fields), type=_read_type(fields, channel))


def _read_json(content: str) -> dict:
    start = content.find("{")
    if start == -1:
        raise InvalidAIResponse("no_json")
    end = content.rfind("}")
    if end > start:
        candidate = content[start : end + 1]
    else:
        candidate = content[start:]
        # Sin llave de cierre solo se acepta si el último valor quedó completo:
        # la reparación daría por bueno un mensaje cortado a la mitad.
        if not candidate.rstrip(" .,\n\t`").endswith(('"', "'")):
            raise InvalidAIResponse("truncated")
    data = json_repair.loads(candidate)
    if not isinstance(data, dict):
        raise InvalidAIResponse("no_json")
    return data


def _unify_names(data: dict) -> dict:
    lowered = {str(key).lower(): value for key, value in data.items()}
    return {
        field: next((lowered[alias] for alias in aliases if alias in lowered), None)
        for field, aliases in _ALIASES.items()
    }


def _resolve_destination(to: object, user_input: str, region: str) -> tuple[str, str]:
    """Devuelve el destinatario tal y como figura en la frase del usuario, y su canal."""
    if isinstance(to, int):
        to = str(to)
    if not isinstance(to, str) or not to.strip():
        raise InvalidAIResponse("missing_destination")
    to = to.strip()

    if _EMAIL.fullmatch(to):
        for email in _EMAIL.findall(user_input):
            if email.lower() == to.lower():
                return email, "email"
        raise InvalidAIResponse("destination_not_in_input")

    written = [match.number for match in find_phones(user_input, region)]
    # La IA puede perder el prefijo: manda el que escribió el usuario. Se compara antes de
    # interpretar el número, porque sin prefijo uno extranjero parecería no válido.
    if not has_prefix(to):
        digits = re.sub(r"[\s().-]", "", to)
        for candidate in written:
            if phonenumbers.national_significant_number(candidate) == digits:
                return to_e164(candidate), "sms"
    number = parse_phone(to, region)
    if number is None:
        raise InvalidAIResponse("invalid_destination")
    for candidate in written:
        if to_e164(candidate) == to_e164(number):
            return to_e164(candidate), "sms"
    raise InvalidAIResponse("destination_not_in_input")


def _read_message(fields: dict) -> str:
    message = fields.get("message")
    if not isinstance(message, str) or not message.strip():
        raise InvalidAIResponse("missing_message")
    return message.strip()


def _read_type(fields: dict, channel: str) -> str:
    declared = fields.get("type")
    if declared is None:
        return channel
    declared = str(declared).strip().lower()
    if declared not in ("email", "sms"):
        raise InvalidAIResponse("invalid_type")
    if declared != channel:
        raise InvalidAIResponse("type_mismatch")
    return declared
