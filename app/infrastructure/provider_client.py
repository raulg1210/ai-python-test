"""Cliente HTTP del provider: motor de IA y envío de notificaciones."""
from dataclasses import asdict

import httpx

from domain.extraction import Notification
from services.ports import PermanentError, TransientError


async def _post(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    try:
        response = await client.post(url, **kwargs)
    except httpx.TimeoutException as error:
        raise TransientError("timeout") from error
    except httpx.TransportError as error:
        raise TransientError("connection") from error
    if response.status_code == 429 or response.status_code >= 500:
        raise TransientError(f"http_{response.status_code}")
    if response.status_code >= 400:
        raise PermanentError(f"http_{response.status_code}")
    return response


class ProviderAI:
    def __init__(self, client: httpx.AsyncClient, timeout: float):
        self._client = client
        self._timeout = timeout

    async def extract(self, system_prompt: str, user_text: str) -> str:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_text}]
        response = await _post(self._client, "/v1/ai/extract", json={"messages": messages},
                               timeout=self._timeout)
        try:
            return str(response.json()["choices"][0]["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise TransientError("bad_response") from error


class ProviderNotifier:
    def __init__(self, client: httpx.AsyncClient, timeout: float):
        self._client = client
        self._timeout = timeout

    async def send(self, notification: Notification, trace_id: str) -> None:
        await _post(self._client, "/v1/notify", json=asdict(notification),
                    params={"trace_id": trace_id}, timeout=self._timeout)
