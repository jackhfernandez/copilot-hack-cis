import asyncio
import gzip
import json
from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from ml.download import DownloadAborted, Downloader, RateLimiter, odometer_km, pending_windows

BASE = "https://example.test/api/integrations/v1"
CODES = {"CLI00001": "ABCDEF0001"}
START, END = date(2026, 10, 1), date(2026, 10, 15)


async def no_sleep(_seconds):
    return None


def payload(request):
    first = request.url.params["from"]
    last = request.url.params["to"]
    day = first[:10]
    return {
        "ok": True,
        "desde": first,
        "hasta": last,
        "historial": {
            "items": [
                {
                    "positions": [
                        {
                            "t": f"{day} 08:00:00",
                            "s": "22",
                            "lat": -12.1,
                            "lng": -77.0,
                            "sensores": {"Movimiento": "ON", "Odómetro Total": "628 km"},
                        }
                    ]
                }
            ]
        },
        "eventos": {
            "items": [{"id": 1, "type": "custom", "message": "Frenado brusco", "latitude": -12.1}],
            "hasMore": False,
        },
    }


def downloader(tmp_path, handler):
    return Downloader(
        BASE,
        SecretStr("secret-key"),
        tmp_path,
        RateLimiter(240, sleep=no_sleep),
        transport=httpx.MockTransport(handler),
        sleep=no_sleep,
    )


def test_downloads_minimized_cache_then_only_what_is_missing(tmp_path):
    requests = []

    def handler(request):
        requests.append(request.url.params["from"][:10])
        assert request.headers["X-API-Key"] == "secret-key"
        return httpx.Response(200, json=payload(request))

    summary = asyncio.run(downloader(tmp_path, handler).run(CODES, START, END))
    assert summary.downloaded == 2 and summary.failed == 0
    files = sorted((tmp_path / "CLI00001").iterdir())
    text = gzip.decompress(files[0].read_bytes()).decode()
    assert "lat" not in text and "-77" not in text and "ABCDEF0001" not in text
    assert json.loads(text)["points"][0] == ["2026-10-01 08:00:00", 22.0, True, 628.0, 0]

    again = asyncio.run(downloader(tmp_path, handler).run(CODES, START, END))
    assert again.requested == 0 and again.cached == 2
    asyncio.run(downloader(tmp_path, handler).run(CODES, START, date(2026, 10, 18)))
    assert requests == ["2026-10-01", "2026-10-08", "2026-10-15"]
    assert not pending_windows(tmp_path / "CLI00001", START, date(2026, 10, 18), 7)


def test_retries_rate_limits_and_server_errors(tmp_path):
    answers = iter([httpx.Response(429, headers={"Retry-After": "0"}), httpx.Response(500)])

    def handler(request):
        return next(answers, None) or httpx.Response(200, json=payload(request))

    client = downloader(tmp_path, handler)
    summary = asyncio.run(client.run(CODES, START, date(2026, 10, 8)))
    assert summary.downloaded == 1 and summary.requested == 3


def test_splits_large_ranges_and_records_unit_errors(tmp_path):
    def handler(request):
        if request.url.path.endswith("ZZZZZZ0009"):
            return httpx.Response(404, json={"error": "code_not_found"})
        span = (
            date.fromisoformat(request.url.params["to"][:10])
            - date.fromisoformat(request.url.params["from"][:10])
        ).days
        if span > 3:
            return httpx.Response(422, json={"error": "range_too_large"})
        return httpx.Response(200, json=payload(request))

    codes = CODES | {"CLI00002": "ZZZZZZ0009"}
    summary = asyncio.run(downloader(tmp_path, handler).run(codes, START, date(2026, 10, 8)))
    assert summary.downloaded == 2
    assert summary.reasons == {"HTTP 404": 1}


def test_rejected_key_aborts_without_leaking(tmp_path):
    client = downloader(tmp_path, lambda _: httpx.Response(401, text="private"))
    with pytest.raises(DownloadAborted) as raised:
        asyncio.run(client.run(CODES, START, END))
    assert "secret-key" not in str(raised.value) and "ABCDEF" not in str(raised.value)
    with pytest.raises(DownloadAborted, match="HTTPS"):
        Downloader("http://example.test", SecretStr("x"), tmp_path, RateLimiter(10))


def test_rate_limiter_respects_window_and_pause():
    now = [0.0]

    async def advance(seconds):
        now[0] += seconds

    async def scenario():
        limiter = RateLimiter(3, now=lambda: now[0], sleep=advance)
        for _ in range(4):
            await limiter.acquire()
        assert now[0] >= 60
        limiter.pause(30)
        await limiter.acquire()
        assert now[0] >= 90

    asyncio.run(scenario())
    with pytest.raises(ValueError):
        RateLimiter(241)


def test_odometer_units():
    assert odometer_km("628 km") == 628
    assert odometer_km("1500 m") == 1.5
    assert odometer_km(None) is None
