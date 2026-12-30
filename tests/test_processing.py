import asyncio

import pytest

from domain.extraction import Notification
from domain.request import Request, Status
from fakes import FakeAI, FakeLimiter, FakeMetrics, FakeNotifier, FakeStore
from services.ports import PermanentError, TransientError
from services.processing import ProcessingSettings, Processor
from services.prompt import SYSTEM_PROMPT

INPUT = "SMS al +34600111222: hola"
GOOD = '{"to": "600111222", "message": "hola", "type": "sms"}'
REFUSAL = "Lo siento, no puedo."
SENT_NOTIFICATION = Notification(to="+34600111222", message="hola", type="sms")


class Scenario:
    def __init__(self, ai=(GOOD,), notifier=(None,), status=Status.QUEUED):
        self.store = FakeStore(Request(id="1", user_input=INPUT, status=status))
        self.ai = FakeAI(*ai)
        self.notifier = FakeNotifier(*notifier)
        self.limiter = FakeLimiter()
        self.metrics = FakeMetrics()

    def run(self, request_id="1", delivery=1):
        processor = Processor(self.store, self.ai, self.notifier, self.limiter,
                              self.metrics, ProcessingSettings(
                                  region="ES", ai_attempts=3, notify_attempts=3,
                                  max_deliveries=3, backoff_seconds=0))
        asyncio.run(processor.process(request_id, delivery))
        return self.store.requests.get("1")


def test_extracts_validates_and_sends():
    scenario = Scenario()

    result = scenario.run()

    assert result.status is Status.SENT
    assert scenario.store.history == ["processing", "sent"]
    assert scenario.notifier.calls == [(SENT_NOTIFICATION, "1")]
    assert scenario.metrics.count("request_finished", status="sent") == 1


def test_sends_the_prompt_and_the_phone_rewritten_for_the_ai():
    scenario = Scenario()

    scenario.run()

    assert scenario.ai.calls == [(SYSTEM_PROMPT, "SMS al +34 600111222: hola")]


@pytest.mark.parametrize("first", [REFUSAL, TransientError("http_500")])
def test_asks_the_ai_again(first):
    scenario = Scenario(ai=(first, GOOD))

    assert scenario.run().status is Status.SENT
    assert len(scenario.ai.calls) == 2
    assert scenario.metrics.count("retry", target="ai") == 1


def test_gives_up_on_the_ai_after_three_attempts():
    scenario = Scenario(ai=(REFUSAL,) * 3)

    result = scenario.run()

    assert (result.status, result.failure_reason) == (Status.FAILED, "no_json")
    assert len(scenario.ai.calls) == 3 and scenario.notifier.calls == []
    assert scenario.metrics.count("ai_rejected", reason="no_json") == 3


def test_retries_the_send_asking_for_room_every_time():
    scenario = Scenario(notifier=(TransientError("timeout"), TransientError("http_429"), None))

    assert scenario.run().status is Status.SENT
    assert len(scenario.ai.calls) == 1
    assert scenario.limiter.acquired == 3


def test_fails_after_three_send_attempts():
    scenario = Scenario(notifier=(TransientError("http_500"),) * 3)

    result = scenario.run()

    assert (result.status, result.failure_reason) == (Status.FAILED, "http_500")


@pytest.mark.parametrize("target", ["ai", "notifier"])
def test_does_not_retry_a_permanent_error(target):
    scenario = Scenario(**{target: (PermanentError("http_401"),)})

    result = scenario.run()

    assert (result.status, result.failure_reason) == (Status.FAILED, "http_401")
    assert len(getattr(scenario, target).calls) == 1


@pytest.mark.parametrize("status", [Status.SENT, Status.FAILED])
def test_skips_a_finished_request(status):
    scenario = Scenario(status=status)

    scenario.run()

    assert scenario.ai.calls == [] and scenario.store.history == []


def test_skips_an_expired_request():
    scenario = Scenario()

    scenario.run(request_id="gone")

    assert scenario.ai.calls == []


def test_resumes_a_recovered_request():
    assert Scenario(status=Status.PROCESSING).run(delivery=2).status is Status.SENT


def test_drops_a_task_on_its_third_delivery():
    scenario = Scenario(status=Status.PROCESSING)

    result = scenario.run(delivery=3)

    assert (result.status, result.failure_reason) == (Status.FAILED, "max_deliveries")
    assert scenario.ai.calls == []


def test_an_unexpected_error_leaves_the_task_to_be_recovered():
    scenario = Scenario(ai=(RuntimeError("bug"),))

    with pytest.raises(RuntimeError):
        scenario.run()

    assert scenario.store.requests["1"].status is Status.PROCESSING
