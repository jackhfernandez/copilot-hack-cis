import asyncio
from datetime import timedelta

import httpx
import pandas as pd
from pydantic import SecretStr

from ml.batch import download_aggregates, load_aggregates
from ml.download import Downloader, RateLimiter
from ml.features import build_features
from ml.gps import load_cache
from ml.policy import load_policy
from ml.preprocessing import BusinessRules

START = pd.Timestamp("2026-10-01").date()
END = pd.Timestamp("2026-10-15").date()
CODES = {"CLI00001": "ABCDEF0001", "CLI00002": "ABCDEF0002", "CLI00003": "ZZZZZZ0009"}


def handler(request):
    if request.url.path.endswith("ZZZZZZ0009"):
        return httpx.Response(404)
    first, last = request.url.params["from"], request.url.params["to"]
    day = pd.Timestamp(first[:10])
    positions = [
        {
            "t": f"{(day + timedelta(days=offset)).date()} {hour}:00:00",
            "s": "33",
            "sensores": {"Movimiento": "ON", "Odómetro Total": f"{1000 + offset * 50 + hour} km"},
        }
        for offset in (0, 1, 3)
        for hour in (8, 23)
    ]
    return httpx.Response(
        200,
        json={
            "ok": True,
            "desde": first,
            "hasta": last,
            "historial": {"items": [{"positions": positions}]},
        },
    )


def downloader(path):
    async def no_sleep(_):
        return None

    return Downloader(
        "https://example.test/api",
        SecretStr("test"),
        path,
        RateLimiter(240, sleep=no_sleep),
        transport=httpx.MockTransport(handler),
        sleep=no_sleep,
    )


def test_batches_keep_only_aggregates_and_match_cached_processing(tmp_path):
    rules = load_policy()["gps"]
    raw, aggregates = tmp_path / "raw", tmp_path / "aggregates"
    report = asyncio.run(
        download_aggregates(downloader(raw), CODES, START, END, aggregates, rules, batch_size=2)
    )
    assert report["incomplete"] == 1 and report["failed_windows"] == 2
    assert not list(raw.rglob("*.json.gz"))

    # Reanudar solo vuelve a pedir el contrato incompleto.
    again = asyncio.run(download_aggregates(downloader(raw), CODES, START, END, aggregates, rules))
    assert again["already_complete"] == 2 and again["requests"] == 2

    cached = tmp_path / "cached"
    asyncio.run(downloader(cached).run(CODES, START, END))
    contracts = sorted(CODES)
    expected = load_cache(cached, contracts, rules)
    actual = load_aggregates(aggregates, contracts)
    snapshots = pd.DataFrame({"id_contrato": contracts, "fecha_corte": str(END)})
    installments = pd.DataFrame(
        columns=["id_contrato", "cuota", "vencimiento", "completada", "refinanciada"]
    ).astype({"vencimiento": "datetime64[ns]", "completada": "datetime64[ns]"})
    pd.testing.assert_frame_equal(
        build_features(snapshots, installments, *actual, BusinessRules()),
        build_features(snapshots, installments, *expected, BusinessRules()),
    )
    assert len(actual[0]) == len(expected[0]) > 0
