"""Búsqueda de hiperparámetros con presupuesto, solo sobre cortes de desarrollo.

Un estudio por familia y conjunto de variables (mismo espacio y presupuesto con y sin GPS).
Cada estudio se guarda al terminar, de modo que una interrupción no pierde el avance.
"""

import json
import time
from pathlib import Path

import optuna
import pandas as pd

from ml.models import SEED, candidate
from ml.policy import load_policy
from ml.train import FEATURE_SETS, folds, merit, out_of_time, score_metrics

FAMILIES = ["catboost", "lightgbm", "xgboost", "hist", "extra", "logistica"]
MAX_TRIALS = 80


def space(family: str, trial: optuna.Trial) -> dict:
    number, integer, choice = trial.suggest_float, trial.suggest_int, trial.suggest_categorical
    if family == "logistica":
        return {
            "C": number("C", 0.003, 3, log=True),
            "class_weight": choice("class_weight", [None, "balanced"]),
        }
    if family == "extra":
        return {
            "max_depth": integer("max_depth", 3, 9),
            "min_samples_leaf": integer("min_samples_leaf", 5, 80, log=True),
            "max_features": number("max_features", 0.15, 0.9),
        }
    if family == "hist":
        return {
            "max_depth": integer("max_depth", 2, 5),
            "learning_rate": number("learning_rate", 0.008, 0.1, log=True),
            "max_iter": integer("max_iter", 60, 350),
            "min_samples_leaf": integer("min_samples_leaf", 20, 200, log=True),
            "l2_regularization": number("l2_regularization", 0.5, 30, log=True),
        }
    if family == "catboost":
        return {
            "depth": integer("depth", 2, 6),
            "learning_rate": number("learning_rate", 0.008, 0.1, log=True),
            "iterations": integer("iterations", 80, 450),
            "l2_leaf_reg": number("l2_leaf_reg", 1, 40, log=True),
            "random_strength": number("random_strength", 0.2, 5, log=True),
            "auto_class_weights": choice("auto_class_weights", [None, "SqrtBalanced"]),
        }
    shared = {
        "learning_rate": number("learning_rate", 0.006, 0.08, log=True),
        "n_estimators": integer("n_estimators", 60, 450),
        "subsample": number("subsample", 0.6, 1.0),
        "colsample_bytree": number("colsample_bytree", 0.4, 1.0),
        "reg_lambda": number("reg_lambda", 0.5, 40, log=True),
        "scale_pos_weight": choice("scale_pos_weight", [1.0, 2.5]),
    }
    if family == "lightgbm":
        return shared | {
            "num_leaves": integer("num_leaves", 3, 24),
            "min_child_samples": integer("min_child_samples", 20, 250, log=True),
        }
    return shared | {
        "max_depth": integer("max_depth", 2, 5),
        "min_child_weight": number("min_child_weight", 1, 60, log=True),
    }


def run_optimization(data, output: Path, minutes: float = 24, restart: bool = False) -> dict:
    optuna.logging.set_verbosity(optuna.logging.ERROR)
    output.mkdir(parents=True, exist_ok=True)
    path = output / "optimizacion.json"
    saved = {"studies": {}}
    if path.is_file() and not restart:
        saved = json.loads(path.read_text(encoding="utf-8"))
    training = data.target.dropna().astype(int)
    splits = folds(training.index, training, data.rules, data.weekly)
    weeks = load_policy()["entrenamiento"]["semanas_prueba"]
    cutoffs = sorted({test[0][1] for _, test in splits})
    start = cutoffs[-max(1, min(weeks, len(cutoffs) - 1))]
    development = [split for split in splits if split[1][0][1] < start]
    pending = [
        (family, name)
        for family in FAMILIES
        for name in FEATURE_SETS
        if f"{family}_{name}" not in saved["studies"]
    ]
    deadline = time.monotonic() + minutes * 60
    for position, (family, name) in enumerate(pending):
        budget = max(20.0, (deadline - time.monotonic()) / (len(pending) - position))
        columns = FEATURE_SETS[name]

        def objective(trial, family=family, columns=columns):
            params = space(family, trial)
            daily = trial.suggest_categorical("daily", [False, True])
            model = candidate("prueba", family, params, daily)
            scored = []
            for step, split in enumerate(development):
                scored.append(
                    out_of_time(
                        model, data.features, training, [split], columns, data.weekly
                    )
                )
                value = merit(score_metrics(pd.concat(scored, ignore_index=True), data.rules))
                trial.report(value, step)
                if trial.should_prune():
                    raise optuna.TrialPruned()
            trial.set_user_attr("params", params)
            return value

        study = optuna.create_study(
            direction="maximize",
            sampler=optuna.samplers.TPESampler(seed=SEED, n_startup_trials=10),
            pruner=optuna.pruners.MedianPruner(n_startup_trials=10, n_warmup_steps=0),
        )
        started = time.monotonic()
        # Se detiene al agotar tiempo, ensayos o tras 30 ensayos sin mejorar.
        study.optimize(objective, n_trials=MAX_TRIALS, timeout=budget, callbacks=[_stall(30)])
        best = study.best_trial
        saved["studies"][f"{family}_{name}"] = {
            "family": family,
            "feature_set": name,
            "params": best.user_attrs["params"],
            "daily": best.params["daily"],
            "development_score": best.value,
            "trials": len(study.trials),
            "pruned": sum(t.state.name == "PRUNED" for t in study.trials),
            "seconds": round(time.monotonic() - started, 1),
        }
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(saved, indent=1), encoding="utf-8")
        temporary.replace(path)
        item = saved["studies"][f"{family}_{name}"]
        print(
            f"[{position + 1}/{len(pending)}] {family} [{name}]: puntaje {best.value:.4f}, "
            f"{item['trials']} ensayos ({item['pruned']} podados), {item['seconds']} s",
            flush=True,
        )
    return saved


def _stall(patience: int):
    def callback(study, trial):
        if trial.number - study.best_trial.number >= patience:
            study.stop()

    return callback
