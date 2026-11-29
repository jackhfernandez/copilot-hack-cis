import asyncio
from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from app.services.tracker import TrackerClient, TrackerUnavailable

BASE = "https://example.test/api/integrations/v1"


def test_counts_only_positions_in_authorized_precutoff_span():
    def endpoint(request):
        assert request.url.path == "/api/integrations/v1/code/ABCDEF0001"
        assert request.headers["X-API-Key"] == "test-only"
        assert request.url.params == httpx.QueryParams(
            {"from": "2026-10-31T00:00:00-05:00", "to": "2026-10-31T23:59:59-05:00"}
        )
        return httpx.Response(
            200,
            json={
                "ok": True,
                "desde": "2026-11-01T02:00:00+00:00",
                "hasta": "2026-11-01T04:59:59+00:00",
                "historial": {
                    "items": [
                        {"positions": None},
                        {
                            "positions": [
                                {"t": "2026-10-31 21:30:00", "lat": 0, "lng": 0},
                                {"t": "2026-10-31 21:30:00"},
                                {"t": "2026-11-01 00:00:00"},
                            ]
                        },
                    ]
                },
            },
        )

    client = TrackerClient(BASE, SecretStr("test-only"), httpx.MockTransport(endpoint))
    coverage = asyncio.run(client.coverage("ABCDEF0001", date(2026, 11, 1)))
    assert coverage.observed_days == 1
    assert coverage.partial_window


@pytest.mark.parametrize("status, message", [(403, "rechazó"), (429, "límite")])
def test_upstream_errors_do_not_expose_response_body(status, message):
    transport = httpx.MockTransport(lambda _: httpx.Response(status, text="private content"))
    client = TrackerClient(BASE, SecretStr("test-only"), transport)
    with pytest.raises(TrackerUnavailable, match=message) as raised:
        asyncio.run(client.coverage("ABCDEF0001", date(2026, 11, 1)))
    assert "private content" not in str(raised.value)
