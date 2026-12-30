import asyncio

from fakes import FakeMetrics
from services.worker import WorkerPool, WorkerSettings

FAST = WorkerSettings(concurrency=2, heartbeat_seconds=0.02, reclaim_every_seconds=0.02)


class FakeQueue:
    def __init__(self, new=(), stale=()):
        self.new, self.stale = list(new), list(stale)
        self.acked, self.touched = [], []
        self.failures = 0

    async def read(self, consumer):
        if self.failures:
            self.failures -= 1
            raise ConnectionError("redis down")
        await asyncio.sleep(0.01)
        return self.new.pop(0) if self.new else None

    async def claim_stale(self, consumer, count):
        claimed, self.stale = self.stale[:count], self.stale[count:]
        return claimed

    async def touch(self, consumer, task):
        self.touched.append(task.entry_id)

    async def ack(self, task):
        self.acked.append(task.entry_id)

    async def depth(self):
        return 5, 2


def run(queue, processor, seconds=0.2, metrics=None):
    async def main():
        pool = WorkerPool(queue, processor, metrics or FakeMetrics(), FAST, error_pause_seconds=0.01)
        pool.start()
        await asyncio.sleep(seconds)
        await pool.stop()

    asyncio.run(main())


class Recorder:
    def __init__(self, delay=0, fail=()):
        self.seen, self.delay, self.fail = [], delay, set(fail)

    async def process(self, request_id, delivery):
        await asyncio.sleep(self.delay)
        if request_id in self.fail:
            raise RuntimeError("bug")
        self.seen.append((request_id, delivery))


def task(entry_id, delivery=1):
    from services.ports import Task
    return Task(entry_id=entry_id, request_id=f"r{entry_id}", delivery=delivery)


def test_processes_and_acknowledges_new_and_recovered_tasks():
    queue = FakeQueue(new=[task("1")], stale=[task("2", delivery=2)])
    processor = Recorder()

    run(queue, processor)

    assert sorted(processor.seen) == [("r1", 1), ("r2", 2)]
    assert sorted(queue.acked) == ["1", "2"]


def test_a_failing_task_stays_pending_and_the_worker_goes_on():
    queue = FakeQueue(new=[task("1"), task("2"), task("3")])

    run(queue, Recorder(fail={"r1"}))

    assert sorted(queue.acked) == ["2", "3"]


def test_survives_a_queue_outage():
    queue = FakeQueue(new=[task("1")])
    queue.failures = 3

    run(queue, Recorder())

    assert queue.acked == ["1"]


def test_sends_heartbeats_while_working():
    queue = FakeQueue(new=[task("1")])

    run(queue, Recorder(delay=0.1))

    assert len(queue.touched) >= 2 and queue.acked == ["1"]


def test_stopping_lets_the_task_in_hand_finish():
    queue = FakeQueue(new=[task("1")])

    run(queue, Recorder(delay=0.1), seconds=0.05)

    assert queue.acked == ["1"]


def test_reports_queue_depth_and_recovered_tasks():
    metrics = FakeMetrics()

    run(FakeQueue(stale=[task("1", delivery=2)]), Recorder(), metrics=metrics)

    assert metrics.gauges["queue_depth"] == 5 and metrics.gauges["queue_pending"] == 2
    assert metrics.count("task_recovered") == 1
