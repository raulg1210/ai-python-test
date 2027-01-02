import json
import time

import pytest

from domain.extraction import InvalidAIResponse, Notification, parse_ai_response

MAIL = "Manda un mail a feda@test.com diciendo hola"
SMS = "SMS al +34 600 111 222: hola"
MAIL_NOTIFICATION = Notification(to="feda@test.com", message="hola", type="email")
CLEAN = '{"to": "feda@test.com", "message": "hola", "type": "email"}'


def parse(content, user_input=MAIL):
    return parse_ai_response(content, user_input, "ES")


def reply(**fields):
    return json.dumps(fields)


@pytest.mark.parametrize("content", [
    CLEAN,
    f"He extraído la información:\n```json\n{CLEAN}\n```",
    f"Output:\n```\n{CLEAN}\n```",
    f"Claro, enviaré hola. En formato JSON: {CLEAN}",
    "{'to': 'feda@test.com', 'message': 'hola', 'type': 'email'}",
    '{to: "feda@test.com", message: "hola", type: "email"}',
    '{"to": "feda@test.com", "message": "hola", "type": "email" ...',
    '{"Recipient": "feda@test.com", "body": "hola", "channel": "email"}',
    '{"To": "feda@test.com", "Message": "hola", "Type": "EMAIL"}',
    '{"destination": "feda@test.com", "text": "hola", "method": "email"}',
    '{"to": "feda@test.com", "message": "hola", "type": "email", "confidence": 0.99}',
])
def test_recovers_a_usable_response(content):
    assert parse(content) == MAIL_NOTIFICATION


def test_deduces_email_when_type_is_missing():
    assert parse(reply(to="feda@test.com", message="hola")).type == "email"


def test_deduces_sms_when_type_is_missing():
    assert parse(reply(to="600111222", message="hola"), SMS).type == "sms"


@pytest.mark.parametrize("ai_destination", ["600111222", "+34600111222", "600 111 222"])
def test_sends_phones_in_international_format(ai_destination):
    result = parse(reply(to=ai_destination, message="hola", type="sms"), SMS)

    assert result.to == "+34600111222"


def test_user_prefix_wins_when_the_ai_drops_it():
    result = parse(reply(to="4155552671", message="hi", type="sms"),
                   "SMS al +1 415 555 2671: hi")

    assert result.to == "+14155552671"


def test_destination_comparison_ignores_case():
    result = parse(reply(to="feda@test.com", message="hola", type="email"),
                   "Manda un mail a Feda@Test.com diciendo hola")

    assert result.to == "Feda@Test.com"


@pytest.mark.parametrize("content, user_input, reason", [
    ("Lo siento, como IA no tengo permitido procesar datos.", MAIL, "no_json"),
    ('{"error": "missing recipient"}', MAIL, "missing_destination"),
    (reply(message="hola", type="email"), MAIL, "missing_destination"),
    (reply(to="pepe", message="hola"), MAIL, "invalid_destination"),
    (reply(to="otro@test.com", message="hola", type="email"), MAIL, "destination_not_in_input"),
    (reply(to="699999999", message="hola", type="sms"), SMS, "destination_not_in_input"),
    (reply(to="+44 600111222", message="hola", type="sms"), SMS, "destination_not_in_input"),
    (reply(to="feda@test.com", type="email"), MAIL, "missing_message"),
    (reply(to="feda@test.com", message="   ", type="email"), MAIL, "missing_message"),
    (reply(to="feda@test.com", message="hola", type="push"), MAIL, "invalid_type"),
    (reply(to="feda@test.com", message="hola", type="sms"), MAIL, "type_mismatch"),
    ('{"to": "feda@test.com", "message": "ho', MAIL, "truncated"),
    ('{"to": "feda@test.com", "message": "hola", "ty', MAIL, "truncated"),
])
def test_rejects_an_unusable_response(content, user_input, reason):
    with pytest.raises(InvalidAIResponse) as error:
        parse(content, user_input)

    assert error.value.reason == reason


def test_searching_the_email_grows_linearly_with_the_text():
    # Una tira larga sin "@" hacía cuadrática la búsqueda: segundos en vez de milisegundos.
    user_input = "a" * 50_000 + " feda@test.com hola"
    started = time.perf_counter()

    assert parse(CLEAN, user_input) == MAIL_NOTIFICATION
    assert time.perf_counter() - started < 1
