from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from ml import installments as ins
from ml.cuotas import read_template, validate_csv
from ml.data import clean_installments
from ml.features import GPS_FEATURES, PAYMENT_FEATURES
from ml.gps import DAILY_COLUMNS
from ml.policy import business_rules, load_policy

RULES = business_rules()
T = pd.Timestamp
CUTOFF = T("2026-10-11")


def make(rows):
    columns = ["id_contrato", "cuota", "vencimiento", "completada", "refinanciada", "primer_pago"]
    frame = pd.DataFrame(rows, columns=columns)
    return clean_installments(frame)


def weekly(contract, first_due, completed, refinanced=()):
    """Cuotas semanales; `completed[i]` es el atraso en días (None = impaga)."""
    rows = []
    for index, delay in enumerate(completed):
        due = T(first_due) + timedelta(weeks=index)
        done = None if delay is None else due + timedelta(days=delay)
        rows.append((contract, index + 1, due, done, index in refinanced, done))
    return rows


def telemetry(contract, last_day, km=60.0):
    days = pd.date_range("2026-09-01", last_day)
    activity = pd.DataFrame(
        [(contract, d, 10, km, 6, 0.0, 0, 0, True) for d in days], columns=DAILY_COLUMNS
    )
    return activity, pd.DataFrame({"id_contrato": contract, "fecha": days})


def test_gps_is_strictly_before_the_due_date_and_within_one_extra_week():
    cutoff = T("2026-11-01")
    limit = {d: ins.gps_cutoff(T(f"2026-11-{d:02d}"), cutoff).day for d in (2, 4, 8, 15)}
    # Primer día NO permitido: GPS hasta el día anterior (2 nov -> 1 nov; 15 nov -> 8 nov).
    assert limit == {2: 2, 4: 4, 8: 8, 15: 9}


def test_population_excludes_mora_including_refinanced_but_not_recent_unpaid():
    cutoff = T("2026-11-01")
    inst = make(
        weekly("late", "2026-10-04", [None, 0, 0, 0, 0])  # vence el 4 oct y sigue impaga
        + weekly("refi", "2026-10-04", [None, 0, 0, 0, 0], refinanced=(0,))
        + weekly("recent", "2026-10-26", [None, 0])  # vence el 26 oct: aún no es mora
        + weekly("paid_on_cutoff", "2026-10-25", [7, 0, 0])  # pagó el propio 1 nov
    )
    assert ins.eligible_contracts(inst, cutoff, RULES) == {"recent", "paid_on_cutoff"}


@pytest.mark.parametrize(
    ("delay", "refinanced", "expected"),
    [(7, False, 1.0), (6, False, 0.0), (None, False, 1.0), (None, True, np.nan), (0, True, np.nan)],
)
def test_label_definition(delay, refinanced, expected):
    due = T("2026-10-04")
    done = pd.NaT if delay is None else due + timedelta(days=delay)
    value = ins.label(due, done, refinanced, T("2026-11-01"), RULES)
    assert (np.isnan(value) and np.isnan(expected)) or value == expected


def test_label_is_unknown_until_it_matures():
    assert np.isnan(ins.label(T("2026-10-26"), pd.NaT, False, T("2026-11-01"), RULES))
    assert ins.label(T("2026-10-25"), pd.NaT, False, T("2026-11-01"), RULES) == 1.0


def _features(inst, activity, coverage):
    rows = ins.build_rows(inst, [CUTOFF], activity, coverage, RULES, T("2026-11-01"))
    return rows[ins.FEATURE_SETS["pagos_gps"]]


def test_features_ignore_payments_and_gps_after_the_allowed_limits():
    base = weekly("A", "2026-09-06", [0, 2, 0, 1, 0, 3, None, None, None])
    changed = weekly("A", "2026-09-06", [0, 2, 0, 1, 0, 3, None, None, None])
    # Pagos posteriores al corte: la cuota del 18 oct (índice 6) pasa a pagarse el 20 oct.
    changed[6] = (*changed[6][:3], T("2026-10-20"), False, T("2026-10-20"))
    activity, coverage = telemetry("A", "2026-10-31")
    # GPS posterior al límite: cambia la actividad desde el 18 oct (vence la cuota 18 oct).
    later = activity.copy()
    later.loc[later.fecha >= T("2026-10-18"), "km"] = 9999.0
    first = _features(make(base), activity, coverage)
    second = _features(make(changed), later, coverage)
    pd.testing.assert_frame_equal(
        first.loc[:, first.columns != "gps_dias_posteriores"].iloc[:1],
        second.loc[:, second.columns != "gps_dias_posteriores"].iloc[:1],
    )


def test_gps_after_the_cutoff_week_never_enters_a_feature():
    inst = make(weekly("A", "2026-09-06", [0, 0, 0, 0, 0, 0, None, None]))
    activity, coverage = telemetry("A", "2026-10-31")
    quiet = ins.build_rows(inst, [CUTOFF], activity, coverage, RULES, T("2026-11-01"))
    spike = activity.copy()
    spike.loc[spike.fecha >= CUTOFF + timedelta(days=8), "km"] = 1e6
    loud = ins.build_rows(inst, [CUTOFF], spike, coverage, RULES, T("2026-11-01"))
    # Hasta corte + 7 días inclusive se permite; desde corte + 8 nunca.
    assert quiet[GPS_FEATURES].equals(loud[GPS_FEATURES])


def test_training_folds_only_use_labels_known_at_the_test_cutoff():
    inst = make(
        sum(
            (weekly(f"C{i}", "2026-08-31", [i % 3 * 4] * 9 + [None] * 3) for i in range(30)),
            [],
        )
    )
    cutoffs = [T("2026-09-06") + timedelta(weeks=k) for k in range(6)]
    activity, coverage = telemetry("C0", "2026-10-31")
    rows = ins.build_rows(inst, cutoffs, activity, coverage, RULES, T("2026-11-01"))
    seen = 0
    for test_cutoff, train, test in ins.temporal_folds(rows, RULES, cutoffs[2:]):
        seen += 1
        assert (train.index.get_level_values("fecha_corte") < test_cutoff).all()
        assert (train.vencimiento <= test_cutoff - timedelta(days=7)).all()
        assert (test.index.get_level_values("fecha_corte") == test_cutoff).all()
    assert seen


def test_scoring_rows_come_from_the_template_and_are_not_labeled():
    inst = make(weekly("A", "2026-10-04", [0, 0, 0, None, None, None]))
    template = pd.DataFrame(
        {
            "id_contrato": ["A", "A"],
            "cuota": [4, 5],
            "vencimiento": [T("2026-11-01"), T("2026-11-08")],
        }
    )
    # Las cuotas 4 y 5 de la serie caen el 25 oct y el 1 nov; se redefine la serie del reto.
    inst = make(weekly("A", "2026-10-12", [0, 0, 0, None]))
    template = pd.DataFrame(
        {
            "id_contrato": ["A", "A"],
            "cuota": [3, 4],
            "vencimiento": [T("2026-10-26"), T("2026-11-02")],
        }
    )
    rows = ins.build_rows(
        inst, [T("2026-10-25")], *telemetry("A", "2026-10-25"), RULES, T("2026-11-01"), template
    )
    assert list(rows.index.get_level_values("cuota")) == [3, 4]
    assert rows.target.isna().all()  # aún no maduraron


def test_csv_validation_detects_problems(tmp_path):
    mapping = load_policy()["tablas_oficiales"]["plantilla_cuota"]
    template = tmp_path / "t.csv"
    template.write_text(
        "codigo_cliente,n_cuota,fecha_esperada,probabilidad\nCLI1,1,2026-11-02,\nCLI1,2,2026-11-09,\n",
        encoding="utf-8",
    )
    read_template(template, mapping)
    good = tmp_path / "ok.csv"
    good.write_text(
        "codigo_cliente,n_cuota,fecha_esperada,probabilidad\nCLI1,1,2026-11-02,0.1\nCLI1,2,2026-11-09,0.2\n",
        encoding="utf-8",
    )
    assert validate_csv(template, good, mapping) == []
    for text, fragment in [
        ("codigo_cliente,n_cuota,fecha_esperada,probabilidad\nCLI1,1,2026-11-02,0.1\n", "Filas"),
        (
            "codigo_cliente,n_cuota,fecha_esperada,probabilidad\nCLI1,2,2026-11-09,0.2\nCLI1,1,2026-11-02,0.1\n",
            "orden",
        ),
        (
            "codigo_cliente,n_cuota,fecha_esperada,probabilidad\nCLI1,1,2026-11-02,1.5\nCLI1,2,2026-11-09,0.2\n",
            "fuera",
        ),
        (
            "codigo_cliente,n_cuota,fecha_esperada,probabilidad\nCLI1,1,2026-11-02,\nCLI1,2,2026-11-09,0.2\n",
            "vacías",
        ),
    ]:
        bad = tmp_path / "bad.csv"
        bad.write_text(text, encoding="utf-8")
        assert any(fragment in problem for problem in validate_csv(template, bad, mapping))


def test_feature_sets_share_the_same_rows():
    assert set(PAYMENT_FEATURES) < set(ins.FEATURE_SETS["pagos"])
    assert set(ins.FEATURE_SETS["pagos"]) < set(ins.FEATURE_SETS["pagos_gps"])


def test_recall20_rounds_up_and_breaks_ties_deterministically():
    cutoff = T("2026-10-04")
    frame = pd.DataFrame(
        {
            "id_contrato": ["B", "A", "C", "D", "E"],
            "fecha_corte": cutoff,
            "cuota": [1, 1, 1, 1, 1],
            "probability": [0.5] * 5,  # empate total
            "target": [0, 1, 0, 0, 1],
        }
    )
    # ceil(0,2 × 5) = 1 fila priorizada; el empate se resuelve por id: gana "A" (atrasada).
    assert ins.recall20(frame, RULES) == 0.5
    assert ins.recall20(frame.assign(target=0), RULES) is None


def test_selection_prefers_recall_and_only_then_secondary_metrics():
    from ml.cuotas import selection_key

    def scores(recall, ap, brier):
        return {"recall_at_20": recall, "average_precision": ap, "brier": brier}

    assert selection_key(scores(0.72, 0.1, 0.2)) > selection_key(scores(0.70, 0.9, 0.01))
    # Dentro de 0,5 pp es empate técnico: decide Average Precision y luego Brier.
    assert selection_key(scores(0.700, 0.6, 0.08)) > selection_key(scores(0.702, 0.5, 0.08))
    assert selection_key(scores(0.700, 0.6, 0.07)) > selection_key(scores(0.700, 0.6, 0.08))


def test_gps_decision_never_reads_the_test_cutoffs():
    import inspect

    from ml import cuotas

    source = inspect.getsource(cuotas.run)
    block = source[source.index("best_gps") : source.index("use_gps =")]
    assert '"test"' not in block and "every(" not in block


def test_experiment_verdict_never_replaces_the_stable_model_on_a_recall_tie():
    from ml.cuota_experiments import decide

    def row(recall):
        return {"development": {"recall_at_20": recall}}

    tie = {"logistica_pagos": row(0.699), "ensamble_w0.75": row(0.699), "catboost_pagos": row(0.66)}
    verdict = decide(tie, "logistica_pagos")
    assert not verdict["supera_al_estable_en_desarrollo"]
    assert verdict["modelo_definitivo"] == "logistica_pagos"
    better = tie | {"catboost_pagos": row(0.72)}
    assert decide(better, "logistica_pagos")["modelo_definitivo"] == "catboost_pagos"


def test_displayed_gps_evidence_only_uses_days_before_the_cutoff():
    from ml.cuotas import context_signals

    activity, coverage = telemetry("A", "2026-11-08")
    spike = activity.copy()
    spike.loc[spike.fecha >= T("2026-11-01"), "km"] = 1e6
    queried = coverage.fecha.to_numpy(dtype="datetime64[ns]")
    before = context_signals(activity, queried, RULES)
    after = context_signals(spike, queried, RULES)
    assert before == after or all(
        (np.isnan(before[k]) and np.isnan(after[k])) or before[k] == after[k] for k in before
    )
