import pytest

from domain.phones import parse_phone, prepare_text_for_ai, to_e164


@pytest.mark.parametrize("raw", [
    "600111222",
    "600-111-222",
    "600 111 222",
    "600.111.222",
    "+34600111222",
    "+34 600 111 222",
    "0034 600 111 222",
    "(+34) 600.111.222",
])
def test_normalizes_spanish_formats_to_international(raw):
    assert to_e164(parse_phone(raw, "ES")) == "+34600111222"


def test_keeps_a_foreign_prefix():
    assert to_e164(parse_phone("+1 415 555 2671", "ES")) == "+14155552671"


@pytest.mark.parametrize("raw", ["12345", "911", "pepe", ""])
def test_rejects_what_is_not_a_phone(raw):
    assert parse_phone(raw, "ES") is None


@pytest.mark.parametrize("text, expected", [
    ("SMS al 600 111 222: hola", "SMS al 600111222: hola"),
    ("SMS al 600.111.222: hola", "SMS al 600111222: hola"),
    ("SMS al +34600111222: hola", "SMS al +34 600111222: hola"),
    ("SMS al 0034 600 111 222: hola", "SMS al +34 600111222: hola"),
])
def test_rewrites_phones_so_the_ai_recognises_them(text, expected):
    assert prepare_text_for_ai(text, "ES") == expected


@pytest.mark.parametrize("text", [
    "Recordatorio: cita a las 10:00, pedido 12345",
    "Enviar email a juan600111222@example.com diciendo hola",
])
def test_leaves_other_numbers_untouched(text):
    assert prepare_text_for_ai(text, "ES") == text
