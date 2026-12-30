import asyncio

import httpx

from infrastructure.metrics import InfluxMetrics


def run(scenario, status=204, max_buffer=1000):
    seen = []

    def handler(request):
        seen.append((request.url.path, dict(request.url.params), request.content.decode()))
        return httpx.Response(status)

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://influx") as client:
            metrics = InfluxMetrics(client, database="notifications", instance="app-1",
                                    flush_seconds=60, max_buffer=max_buffer)
            await scenario(metrics)

    asyncio.run(main())
    return seen


def writes(seen):
    return [body.splitlines() for path, _, body in seen if path == "/write"]


def test_sends_the_points_in_one_batch_with_unique_timestamps():
    async def scenario(metrics):
        metrics.increment("request_finished", status="failed", reason="no_json")
        metrics.increment("request_finished", status="failed", reason="no_json")
        metrics.timing("ai", 1.5)
        metrics.gauge("queue_depth", 7)
        await metrics.flush()

    [lines] = writes(run(scenario))

    assert lines[0].startswith("request_finished,instance=app-1,reason=no_json,status=failed value=1 ")
    assert lines[2].startswith("ai,instance=app-1 value=1.5 ")
    assert lines[3].startswith("queue_depth,instance=app-1 value=7 ")
    assert len({line.rsplit(" ", 1)[1] for line in lines}) == 4


def test_nothing_to_send_means_no_call():
    assert writes(run(lambda metrics: metrics.flush())) == []


def test_creates_its_database_on_start_and_sends_what_is_left_on_stop():
    async def scenario(metrics):
        await metrics.start()
        metrics.increment("ai_call")
        await metrics.stop()

    seen = run(scenario)

    assert seen[0][0:2] == ("/query", {"q": 'CREATE DATABASE "notifications"'})
    assert len(writes(seen)) == 1


def test_a_failing_influx_never_breaks_the_caller():
    async def scenario(metrics):
        metrics.increment("ai_call")
        await metrics.flush()
        await metrics.flush()

    assert len(writes(run(scenario, status=500))) == 1  # el lote se descarta


def test_the_buffer_is_bounded():
    async def scenario(metrics):
        for _ in range(10):
            metrics.increment("ai_call")
        await metrics.flush()

    [lines] = writes(run(scenario, max_buffer=3))

    assert len(lines) == 3
