"""Evidencia científica: incertidumbre, selección anidada, ablación y curva de capacidad."""

import numpy as np
import pandas as pd

from ml.evaluate import priority_size
from ml.preprocessing import BusinessRules

SEED = 42


def _arrays(scored: pd.DataFrame, columns: list[str]) -> list[dict]:
    """Por corte: etiqueta, contrato y orden descendente de cada estrategia."""
    groups = []
    for _, group in scored.sort_values("id_contrato").groupby("fecha_corte"):
        groups.append(
            {
                "target": group.target.to_numpy(float),
                "contract": group.contract_code.to_numpy(),
                "order": {
                    c: np.argsort(-group[c].to_numpy(float), kind="stable") for c in columns
                },
            }
        )
    return groups


def _recall(groups: list[dict], column: str, weights: list[np.ndarray], fraction: float):
    hits = positives = 0.0
    for group, weight in zip(groups, weights):
        order = group["order"][column]
        w, y = weight[order], group["target"][order]
        total = w.sum()
        if not total:
            continue
        # La última fila admitida puede entrar parcialmente cuando tiene peso mayor que uno.
        before = np.cumsum(w) - w
        taken = np.clip(priority_size(total, fraction) - before, 0, w)
        hits += float((taken * y).sum())
        positives += float((w * y).sum())
    return hits / positives if positives else np.nan


def paired_bootstrap(
    base: pd.DataFrame,
    advanced: pd.DataFrame,
    rules: BusinessRules,
    rounds: int = 2000,
    resample_cutoffs: bool = False,
) -> dict | None:
    """Intervalo 95% de la mejora en Recall@20% remuestreando contratos completos.

    Con `resample_cutoffs` también se remuestrean semanas (dependencia temporal); con tan pocos
    cortes ese intervalo es solo orientativo.
    """
    keys = ["id_contrato", "fecha_corte"]
    merged = base[[*keys, "target", "probability"]].merge(
        advanced[[*keys, "probability"]], on=keys, suffixes=("_base", "_adv")
    )
    merged["contract_code"] = pd.factorize(merged.id_contrato)[0]
    groups = _arrays(merged, ["probability_base", "probability_adv"])
    contracts = merged.contract_code.nunique()
    random = np.random.default_rng(SEED)
    deltas = []
    for _ in range(rounds):
        counts = np.bincount(random.integers(0, contracts, contracts), minlength=contracts)
        chosen = (
            np.bincount(random.integers(0, len(groups), len(groups)), minlength=len(groups))
            if resample_cutoffs
            else np.ones(len(groups))
        )
        weights = [counts[g["contract"]].astype(float) for g in groups]
        used = [(g, w, k) for g, w, k in zip(groups, weights, chosen) if k]
        expanded = [g for g, _, k in used for _ in range(int(k))]
        repeated = [w for _, w, k in used for _ in range(int(k))]
        first = _recall(expanded, "probability_base", repeated, rules.priority_fraction)
        second = _recall(expanded, "probability_adv", repeated, rules.priority_fraction)
        if not np.isnan(first):
            deltas.append(second - first)
    if not deltas:
        return None
    deltas = np.asarray(deltas)
    low, high = np.percentile(deltas, [2.5, 97.5])
    return {
        "low": float(low),
        "high": float(high),
        "rounds": int(deltas.size),
        "share_positive": float((deltas > 0).mean()),
    }


def capacity_curve(strategies: dict[str, pd.DataFrame], fractions=None) -> list[dict]:
    """Recall alcanzado según la fracción de contratos que cobranzas puede atender."""
    fractions = fractions or [0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5]
    rows = []
    for fraction in fractions:
        row = {"fraction": fraction}
        for name, scored in strategies.items():
            ordered = scored.sort_values(["probability", "id_contrato"], ascending=[False, True])
            hits = sum(
                group.head(priority_size(len(group), fraction)).target.sum()
                for _, group in ordered.groupby("fecha_corte")
            )
            row[name] = float(hits / scored.target.sum())
        rows.append(row)
    return rows


def early_delay_finding(features: pd.DataFrame, labeled: pd.Series, rules: BusinessRules) -> dict:
    """Riesgo de llegar a 7+ días según el atraso vigente, con intervalo por contrato."""
    frame = pd.DataFrame(
        {
            "contract": labeled.index.get_level_values(0),
            "cutoff": labeled.index.get_level_values(1),
            "late": features.loc[labeled.index].dias_atraso_actual.gt(0).to_numpy(),
            "target": labeled.astype(int).to_numpy(),
        }
    )

    def rates(sample: pd.DataFrame) -> tuple[float, float]:
        grouped = sample.groupby("late").target.mean()
        return float(grouped.get(True, np.nan)), float(grouped.get(False, np.nan))

    late, current = rates(frame)
    stats = frame.groupby(["contract", "late"]).target.agg(["sum", "size"]).unstack(fill_value=0)
    sums = stats["sum"].reindex(columns=[False, True], fill_value=0).to_numpy(float)
    sizes = stats["size"].reindex(columns=[False, True], fill_value=0).to_numpy(float)
    random = np.random.default_rng(SEED)
    ratios = []
    for _ in range(2000):
        pick = random.integers(0, len(sums), len(sums))
        s, n = sums[pick].sum(axis=0), sizes[pick].sum(axis=0)
        if n.all() and s[0]:
            ratios.append((s[1] / n[1]) / (s[0] / n[0]))
    weekly = []
    for cutoff, group in frame.groupby("cutoff"):
        a, b = rates(group)
        weekly.append(
            {
                "cutoff": cutoff.date().isoformat(),
                "rate_late": None if np.isnan(a) else round(a, 4),
                "rate_current": None if np.isnan(b) else round(b, 4),
            }
        )
    low, high = (np.percentile(ratios, [2.5, 97.5]) if ratios else (np.nan, np.nan))
    return {
        "rate_late": late,
        "rate_current": current,
        "relative_risk": late / current if current else None,
        "interval": None if np.isnan(low) else {"low": float(low), "high": float(high)},
        "rows_late": int(frame.late.sum()),
        "rows_current": int((~frame.late).sum()),
        "share_of_rows": float(frame.late.mean()),
        "share_of_new_defaults": float(frame[frame.target == 1].late.mean()),
        "weekly": weekly,
    }
