"""Cartera y telemetría 100% sintéticas para demostración y pruebas.

El generador introduce a propósito una relación entre menor uso y atraso posterior, para
ejercitar el recorrido completo. Sus métricas NO dicen nada sobre la cartera real.
"""

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ml.data import INSTALLMENT_COLUMNS, clean_installments
from ml.download import write_json_gz

DEMO_CUTOFF = date(2026, 11, 1)
GPS_START = date(2026, 8, 31)


def generate(
    cache: Path, contracts: int = 320, cutoff: date = DEMO_CUTOFF, seed: int = 7
) -> pd.DataFrame:
    random = np.random.default_rng(seed)
    rows = []
    for position in range(contracts):
        contract = f"DEMO-{position + 1:04d}"
        discipline = random.beta(5, 1.6)
        habitual_km = float(random.uniform(70, 190))
        first = date(2026, 5, 3) + timedelta(days=int(random.integers(0, 90)))
        weeks = (cutoff - first).days // 7 + 4
        # Un episodio de estrés reduce el uso y, una o dos semanas después, los pagos.
        stress_week = int(random.integers(5, weeks)) if random.random() < 0.75 else None
        severity = float(random.beta(2, 1.5))
        duration = int(random.integers(3, 8))
        carried = 0
        for number in range(1, weeks + 1):
            due = first + timedelta(weeks=number - 1)
            stressed = stress_week is not None and 1 <= number - stress_week <= duration
            late_chance = (1 - discipline) * 0.6 + (severity * 0.75 if stressed else 0)
            if random.random() < late_chance:
                delay = int(random.geometric(0.28 if stressed else 0.45))
                if stressed and random.random() < severity * 0.6:
                    delay += int(random.integers(5, 14))
            else:
                delay = 0
            delay = max(delay, carried - 7)
            carried = delay
            completed = due + timedelta(days=delay)
            known = completed if completed < cutoff and due < cutoff else None
            rows.append((contract, number, due, known, False))

        offline = random.random() < 0.06
        odometer = float(random.uniform(1000, 40000))
        day = GPS_START
        by_week: dict[date, list] = {}
        while day < cutoff:
            week = (day - first).days // 7 + 1
            usage = 1.0
            if stress_week is not None and 0 <= week - stress_week < duration:
                usage = 1 - severity * 0.65
            silent = random.random() < (0.55 if offline else 0.04)
            window = GPS_START + timedelta(days=((day - GPS_START).days // 7) * 7)
            points = by_week.setdefault(window, [])
            if not silent:
                works = random.random() < 0.9 * (0.4 + 0.6 * usage)
                distance = max(0.0, random.normal(habitual_km * usage, 18)) if works else 0.0
                hours = int(np.clip(round(distance / 17), 1, 14))
                begin = int(random.integers(5, 12))
                for step in range(hours + 1):
                    hour = min(23, begin + step)
                    speed = (
                        float(np.clip(random.normal(32, 17), 0, 110))
                        if works and step < hours
                        else 0.0
                    )
                    points.append(
                        [
                            f"{day} {hour:02d}:{int(random.integers(0, 59)):02d}:00",
                            round(speed),
                            speed > 5,
                            round(odometer + distance * step / hours, 1),
                            int(speed > 0 and random.random() < 0.015),
                        ]
                    )
                odometer += distance
            day += timedelta(days=1)
        for window, points in by_week.items():
            upper = min(window + timedelta(days=7), cutoff)
            write_json_gz(
                cache / contract / f"{window}_{upper}.json.gz",
                {
                    "desde": f"{window}T05:00:00+00:00",
                    "hasta": f"{upper}T04:59:59+00:00",
                    "points": points,
                    "events": [],
                },
            )
    return clean_installments(pd.DataFrame(rows, columns=INSTALLMENT_COLUMNS))
