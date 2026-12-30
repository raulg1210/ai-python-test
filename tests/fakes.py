"""Sustitutos en memoria de Redis y del provider."""
from dataclasses import replace


class FakeStore:
    def __init__(self, *requests):
        self.requests = {request.id: replace(request) for request in requests}
        self.queue = []
        self.history = []

    async def get(self, request_id):
        request = self.requests.get(request_id)
        return replace(request) if request else None

    async def save(self, request):
        self.requests[request.id] = replace(request)
        self.history.append(request.status.value)

    async def enqueue_once(self, request_id):
        if request_id in self.queue:
            return False
        self.queue.append(request_id)
        return True


class Scripted:
    """Devuelve (o lanza) las respuestas en orden y recuerda las llamadas."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    async def _next(self, *args):
        self.calls.append(args)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeAI(Scripted):
    async def extract(self, system_prompt, user_text):
        return await self._next(system_prompt, user_text)


class FakeNotifier(Scripted):
    async def send(self, notification, trace_id):
        return await self._next(notification, trace_id)


class FakeLimiter:
    def __init__(self):
        self.acquired = 0

    async def acquire(self):
        self.acquired += 1


class FakeMetrics:
    def __init__(self):
        self.counts = []
        self.timings = []
        self.gauges = {}

    def increment(self, name, **tags):
        self.counts.append((name, tags))

    def gauge(self, name, value):
        self.gauges[name] = value

    def timing(self, name, seconds):
        self.timings.append(name)

    def count(self, name, **tags):
        return sum(1 for n, t in self.counts if n == name and tags.items() <= t.items())
