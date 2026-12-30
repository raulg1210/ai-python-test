import pytest

from domain.request import InvalidTransition, Request, Status


def request(status=Status.QUEUED):
    return Request(id="1", user_input="hola", status=status)


def test_goes_from_queued_to_processing_to_sent():
    r = request()
    r.start()
    assert r.status is Status.PROCESSING
    r.mark_sent()
    assert r.status is Status.SENT and r.finished


def test_records_why_it_failed():
    r = request(Status.PROCESSING)
    r.mark_failed("no_json")
    assert (r.status, r.failure_reason, r.finished) == (Status.FAILED, "no_json", True)


def test_a_recovered_task_can_be_started_again():
    r = request(Status.PROCESSING)
    r.start()
    assert r.status is Status.PROCESSING


@pytest.mark.parametrize("status", [Status.SENT, Status.FAILED])
def test_a_finished_request_does_not_change(status):
    for change in (Request.start, Request.mark_sent, lambda r: r.mark_failed("x")):
        with pytest.raises(InvalidTransition):
            change(request(status))


def test_cannot_be_sent_without_processing():
    with pytest.raises(InvalidTransition):
        request().mark_sent()
