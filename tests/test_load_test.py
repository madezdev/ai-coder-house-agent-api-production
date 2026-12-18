import httpx
import pytest

from scripts.load_test import wait_for_api


@pytest.mark.anyio
async def test_wait_for_api_retries_during_startup() -> None:
    attempts = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadError("API starting", request=request)
        return httpx.Response(200, json={"status": "ok"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        await wait_for_api(client, "http://test", timeout_seconds=5)

    assert attempts == 2
