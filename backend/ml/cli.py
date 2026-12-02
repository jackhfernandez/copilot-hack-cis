"""Comandos locales. Ninguno envía datos a terceros ni imprime registros individuales.

python -m ml.cli demo          Genera la demostración con datos sintéticos
python -m ml.cli inspeccionar  Muestra solo esquemas (hojas, columnas, nombres de variables)
python -m ml.cli descargar     Descarga incremental del GPS a la carpeta privada
python -m ml.cli entrenar      Entrena, valida y genera CSV, alertas y métricas
"""

import argparse
import asyncio
import csv
import os
import sys
import traceback
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from app.config import ROOT, Settings, private_dir

OFFICIAL_TABLES = ("viajes", "puntos_gps", "contratos", "pagos", "estados_semanales", "evaluacion")
SAFE_LABEL_LENGTH = 60
# Textos fijos del propio proyecto: no contienen valores de los datos y pueden mostrarse.
SAFE_MESSAGES = frozenset(
    {
        "No se pudo leer el Excel de cuotas y pagos. Revisa el archivo y su formato.",
        "El archivo no contiene un Excel válido.",
        "La cuota no tiene identificadores o vencimiento válidos.",
        "Fecha de pago no reconocida.",
        "La unidad está asociada a más de un contrato.",
        "El contrato tiene más de una unidad.",
        "Hay cuotas duplicadas con datos distintos.",
        "Hay cuotas sin fecha de vencimiento.",
    }
)


def settings() -> Settings:
    return Settings(_env_file=[ROOT / ".env", private_dir() / ".env"])


def workbook_path(config: Settings) -> Path:
    configured = config.millennium_workbook_path
    if configured:
        return (ROOT / configured).resolve()
    return private_dir() / "millennium-cuotas-y-pagos-1nov.xlsx"


def demo(arguments) -> None:
    from ml.pipeline import run_pipeline
    from ml.synthetic import DEMO_CUTOFF, generate

    output = Path(arguments.salida or ROOT / "artifacts" / "demo")
    cache = output / "gps_sintetico"
    print("Generando cartera y telemetría sintéticas...")
    installments = generate(cache, contracts=arguments.contratos)
    metrics = run_pipeline(
        installments,
        cache,
        output,
        cutoff=DEMO_CUTOFF,
        source="simulado",
        allow_derived=True,
    )
    summarize(metrics, output)
    from ml.cuotas import demo as quotas_demo
    from ml.gps import load_cache
    from ml.policy import load_policy

    activity, coverage = load_cache(
        cache, sorted(installments.id_contrato.unique()), load_policy()["gps"]
    )
    quotas_demo(installments, activity, coverage, output)
    print("Riesgo por cuota (sintético) generado.")


def inspect(_arguments) -> None:
    """Imprime esquemas, nunca valores de datos."""
    from openpyxl import load_workbook

    from app.services.workbook import COLUMNS, SHEET, _decode_workbook

    directory = private_dir()
    print(f"Carpeta privada: {directory} (existe: {directory.is_dir()})")
    config = settings()
    print(f"MILLENNIUM_API_KEY configurada: {bool(config.millennium_api_key.get_secret_value())}")
    print(f"MILLENNIUM_API_BASE_URL configurada: {bool(config.millennium_api_base_url)}")
    path = workbook_path(config)
    print(f"Excel de cuotas encontrado: {path.is_file()}")
    found = set()
    if path.is_file():
        from io import BytesIO
        from zipfile import is_zipfile

        binary = is_zipfile(path)
        stream = path if binary else BytesIO(_decode_workbook(path.read_bytes()))
        book = load_workbook(stream, read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                header = next(sheet.iter_rows(max_row=1, values_only=True), ())
                found.add(sheet.title.strip().lower())
                if sheet.title == SHEET:
                    missing = [name for name in COLUMNS if name not in header]
                    print(f"  Hoja '{sheet.title}': columnas {list(header)}")
                    print(f"    Columnas requeridas faltantes: {missing or 'ninguna'}")
                else:
                    # Otras hojas pueden ser texto libre: solo nombre y número de columnas.
                    print(f"  Hoja '{sheet.title}': {len(header)} columnas")
        finally:
            book.close()
    if path.is_file():
        from ml.data import load_installments

        # Misma lectura que usan la descarga y el entrenamiento; solo se muestran totales.
        installments, codes = load_installments(path)
        print(f"Lectura de cuotas: correcta ({len(codes)} contratos, {len(installments)} cuotas)")
    if directory.is_dir():
        for file in sorted(directory.iterdir()):
            stem = file.stem.lower()
            if stem in OFFICIAL_TABLES and file.suffix == ".csv":
                found.add(stem)
                with file.open(encoding="utf-8-sig", errors="replace") as handle:
                    header = next(csv.reader(handle), [])
                print(f"  {file.name}: {[name[:SAFE_LABEL_LENGTH] for name in header]}")
            elif stem in OFFICIAL_TABLES:
                found.add(stem)
                print(f"  {file.name}: presente")
    print("\nDisponibilidad de tablas oficiales:")
    for name in OFFICIAL_TABLES:
        print(f"  {name:18s} {'DISPONIBLE' if name in found else 'FALTA'}")
    for name in ("estados_semanales", "evaluacion"):
        if name not in found:
            print(f"BLOQUEO: falta '{name}'. Solo se podrá entrenar/predecir en modo provisional.")


def download(arguments) -> None:
    from ml.data import load_installments
    from ml.download import DownloadAborted, Downloader, RateLimiter
    from ml.policy import load_policy

    config = settings()
    cutoff = config.millennium_cutoff_date
    start = date.fromisoformat(arguments.desde or load_policy()["entrenamiento"]["inicio_gps"])
    if start >= cutoff:
        raise SystemExit("La fecha inicial debe ser anterior al corte.")
    _, codes = load_installments(workbook_path(config))
    if arguments.limite_contratos:
        codes = dict(sorted(codes.items())[: arguments.limite_contratos])
    cache = private_dir() / "gps_cache"
    lock = cache / ".descarga.lock"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise SystemExit(
            f"Ya hay una descarga activa. Si se interrumpió, elimina {lock}."
        ) from None
    os.close(descriptor)

    def progress(done: int, total: int) -> None:
        if done % 25 == 0 or done == total:
            print(f"  {done}/{total} ventanas", flush=True)

    try:
        downloader = Downloader(
            config.millennium_api_base_url or "https://millenniumtracker.com/api/integrations/v1",
            config.millennium_api_key,
            cache,
            RateLimiter(arguments.por_minuto),
        )
        print(
            f"Descargando {len(codes)} unidades, {start} a {cutoff - timedelta(days=1)}, "
            f"máximo {arguments.por_minuto} peticiones/min (límite compartido: 240)."
        )
        summary = asyncio.run(
            downloader.run(codes, start, cutoff, days=arguments.dias, progress=progress)
        )
    except DownloadAborted as error:
        raise SystemExit(str(error)) from None
    except KeyboardInterrupt:
        raise SystemExit("Interrumpido. Vuelve a ejecutar para continuar desde la caché.") from None
    finally:
        lock.unlink(missing_ok=True)
    print(
        f"Listo. Ventanas nuevas: {summary.downloaded}; ya en caché: {summary.cached}; "
        f"fallidas: {summary.failed} {summary.reasons or ''}; peticiones: {summary.requested}."
    )
    if summary.clipped:
        print(
            f"Aviso: {summary.clipped} ventanas llegaron recortadas "
            "(la clave puede limitar el intervalo). Se registran como no consultadas."
        )


def download_week(arguments) -> None:
    """GPS posterior al corte (2-8 nov) solo de los clientes de la plantilla por cuota.

    Agregados en una carpeta aparte; no toca ni repite septiembre y octubre.
    """
    import asyncio as aio

    from ml.batch import download_aggregates
    from ml.data import load_installments
    from ml.download import DownloadAborted, Downloader, RateLimiter
    from ml.policy import load_policy

    config = settings()
    policy = load_policy()
    mapping = policy["tablas_oficiales"]["plantilla_cuota"]
    template = pd.read_csv(
        private_dir() / "plantilla_predicciones_cuota.csv", dtype=str, encoding="utf-8-sig"
    )
    wanted = set(template[mapping["id_contrato"]].str.strip())
    _, codes = load_installments(workbook_path(config))
    codes = {contract: code for contract, code in sorted(codes.items()) if contract in wanted}
    start, end = date.fromisoformat(arguments.desde), date.fromisoformat(arguments.hasta)
    folder = private_dir() / "gps_semana2"
    downloader = Downloader(
        config.millennium_api_base_url or "https://millenniumtracker.com/api/integrations/v1",
        config.millennium_api_key,
        folder / "tmp",
        RateLimiter(arguments.por_minuto),
        workers=arguments.trabajadores,
    )
    print(f"Unidades: {len(codes)} de {len(wanted)} clientes; {start} a {end - timedelta(days=1)}")
    try:
        report = aio.run(
            download_aggregates(
                downloader,
                codes,
                start,
                end,
                folder / "agregados",
                policy["gps"],
                batch_size=40,
                days=(end - start).days,
                progress=lambda done, total: print(f"  {done}/{total}", flush=True),
            )
        )
    except DownloadAborted as error:
        raise SystemExit(str(error)) from None
    print(report)


def quotas(arguments) -> None:
    from ml.cuotas import run

    data = private_dir()
    summary = run(
        data,
        Path(arguments.salida or data / "salidas" / "cuotas"),
        force_payments_only=arguments.solo_pagos,
        daily=arguments.diarios,
    )
    chosen = summary["seleccionado"]
    print(
        f"Modelo: {chosen['modelo']} [{chosen['variables']}]; "
        f"cuotas: {summary['prediccion']['cuotas']}"
    )


def aggregated_telemetry(directory: Path, contracts: list[str]):
    """Agregados diarios recuperados del respaldo (no requieren la API)."""
    from ml.batch import load_aggregates

    folder = directory / "agregados_gps"
    if not any(folder.glob("*.json.gz")):
        return None
    return load_aggregates(folder, contracts)


def optimize(arguments) -> None:
    from ml.data import load_installments
    from ml.optimize import run_optimization
    from ml.pipeline import prepare_dataset

    config = settings()
    directory = private_dir()
    output = Path(arguments.salida or directory / "salidas")
    installments, codes = load_installments(workbook_path(config))
    data = prepare_dataset(
        installments,
        directory / "gps_cache",
        cutoff=config.millennium_cutoff_date,
        official=directory,
        allow_derived=arguments.etiquetas == "derivadas",
        telemetry=aggregated_telemetry(directory, sorted(codes)),
    )
    run_optimization(data, output, minutes=arguments.minutos, restart=arguments.reiniciar)


def recover(_arguments) -> None:
    from ml.restore import restore

    directory = private_dir()
    if not directory.is_dir():
        raise SystemExit(f"No existe la carpeta privada: {directory}")
    for name, result in restore(directory).items():
        if result is None:
            print(f"  {name}: no encontrado (se omite)")
        else:
            print(f"  {name}: {result['added']} extraídos, {result['kept']} ya existían")
    total = len(list((directory / "agregados_gps").glob("*.json.gz")))
    print(f"Agregados GPS disponibles: {total} (no se usa la API)")


def validate(arguments) -> None:
    from ml.policy import load_policy
    from ml.submission import TEMPLATE_NAME, check_submission

    directory = private_dir()
    submission = Path(
        arguments.archivo or directory / "salidas" / "entrega" / "predicciones_millennium.csv"
    )
    mapping = load_policy()["tablas_oficiales"]["plantilla"]
    problems = check_submission(directory / TEMPLATE_NAME, submission, mapping)
    if problems:
        raise SystemExit("CSV NO VÁLIDO:\n  " + "\n  ".join(problems))
    print(f"CSV válido frente a la plantilla: {submission}")


def deliver(_arguments) -> None:
    """Valida ambos CSV frente a sus plantillas y los copia a predicciones/ del repositorio."""
    import hashlib
    import shutil

    from ml.cuotas import validate_csv
    from ml.policy import load_policy
    from ml.submission import TEMPLATE_NAME, check_submission

    data = private_dir()
    mappings = load_policy()["tablas_oficiales"]
    contract = data / "salidas" / "entrega" / "predicciones_millennium.csv"
    quota = data / "salidas" / "cuotas" / "predicciones_cuota.csv"
    problems = check_submission(data / TEMPLATE_NAME, contract, mappings["plantilla"])
    problems += validate_csv(
        data / "plantilla_predicciones_cuota.csv", quota, mappings["plantilla_cuota"]
    )
    if problems:
        raise SystemExit("ENTREGA NO VÁLIDA:\n  " + "\n  ".join(problems))
    target = ROOT / "predicciones"
    target.mkdir(exist_ok=True)
    files = ((contract, "predicciones_contrato.csv"), (quota, "predicciones_cuota.csv"))
    for source, name in files:
        shutil.copyfile(source, target / name)
        text = (target / name).read_bytes()
        rows = text.count(b"\n") - 1
        print(f"{name}: {rows} filas, sha256 {hashlib.sha256(text).hexdigest()[:16]}")
    print(f"Ambos CSV son válidos y están en {target}")


def train(arguments) -> None:
    from ml.data import load_installments
    from ml.pipeline import MissingLabels, run_pipeline

    config = settings()
    directory = private_dir()
    output = Path(arguments.salida or directory / "salidas")
    installments, codes = load_installments(workbook_path(config))
    try:
        metrics = run_pipeline(
            installments,
            directory / "gps_cache",
            output,
            cutoff=config.millennium_cutoff_date,
            source="real",
            official=directory,
            allow_derived=arguments.etiquetas == "derivadas",
            telemetry=aggregated_telemetry(directory, sorted(codes)),
        )
    except MissingLabels as error:
        raise SystemExit(str(error)) from None
    summarize(metrics, output)
    covered, total = metrics["data"]["contracts_with_gps"], metrics["data"]["contracts"]
    if covered < total:
        print(
            f"AVISO: solo {covered} de {total} contratos tienen telemetría en caché. "
            "La comparación con GPS no es válida hasta completar `descargar`."
        )


def summarize(metrics: dict, output: Path) -> None:
    comparison = metrics["gps_comparison"]

    def shown(value) -> str:
        return "n/d" if value is None else f"{value:.1%}"

    print(f"\nEtiquetas: {metrics['label_source']} | Evaluación: {metrics['evaluation_source']}")
    print(
        f"Modelo operativo: {metrics['selected']['model']} [{metrics['selected']['feature_set']}]"
    )
    print(f"Mismo modelo ({comparison['model']}) Recall@20% sin GPS vs con GPS:")
    for period, label in (("development", "desarrollo"), ("test", "prueba")):
        print(
            f"  {label:10s} {shown(comparison['pagos'][period]['recall_at_20'])} -> "
            f"{shown(comparison['pagos_gps'][period]['recall_at_20'])} "
            f"({comparison['pagos'][period]['positives']} positivos)"
        )
    print(f"Regla sin ML (prueba): {shown(metrics['heuristic']['test']['recall_at_20'])}")
    print(f"Salidas en: {output}")


def safe_report(error: BaseException) -> str:
    """Diagnóstico compartible: tipos de error y líneas de código, nunca valores."""
    lines = ["ERROR (este diagnóstico no incluye datos ni claves; puedes compartirlo):"]
    current: BaseException | None = error
    while current is not None:
        message = str(current) if str(current) in SAFE_MESSAGES else "(mensaje oculto)"
        lines.append(f"  {type(current).__name__}: {message}")
        for frame in traceback.extract_tb(current.__traceback__)[-4:]:
            lines.append(f"    {Path(frame.filename).name}:{frame.lineno} en {frame.name}")
        current = current.__cause__ or current.__context__
    kinds = {type(error).__name__, type(error.__cause__).__name__}
    if "PermissionError" in kinds:
        lines.append("Sugerencia: cierra el Excel (u otro programa que lo use) y repite.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m ml.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("demo")
    sub.add_argument("--contratos", type=int, default=320)
    sub.add_argument("--salida")
    sub.set_defaults(run=demo)
    commands.add_parser("inspeccionar").set_defaults(run=inspect)
    sub = commands.add_parser("descargar")
    sub.add_argument("--desde", help="AAAA-MM-DD; por defecto politica.json")
    sub.add_argument("--dias", type=int, default=7, help="días por petición")
    sub.add_argument("--por-minuto", type=int, default=120)
    sub.add_argument("--limite-contratos", type=int, help="prueba con N unidades")
    sub.set_defaults(run=download)
    sub = commands.add_parser("entrenar")
    sub.add_argument("--etiquetas", choices=["oficiales", "derivadas"], default="oficiales")
    sub.add_argument("--salida")
    sub.set_defaults(run=train)
    sub = commands.add_parser("optimizar")
    sub.add_argument("--etiquetas", choices=["oficiales", "derivadas"], default="oficiales")
    sub.add_argument("--minutos", type=float, default=24)
    sub.add_argument("--reiniciar", action="store_true")
    sub.add_argument("--salida")
    sub.set_defaults(run=optimize)
    commands.add_parser("entregar").set_defaults(run=deliver)
    sub = commands.add_parser("cuotas")
    sub.add_argument("--salida")
    sub.add_argument("--solo-pagos", action="store_true")
    sub.add_argument("--diarios", action="store_true", help="cortes diarios para entrenar")
    sub.set_defaults(run=quotas)
    sub = commands.add_parser("semana2")
    sub.add_argument("--desde", default="2026-11-02")
    sub.add_argument("--hasta", default="2026-11-09", help="exclusivo")
    sub.add_argument("--trabajadores", type=int, default=10)
    sub.add_argument("--por-minuto", type=int, default=100)
    sub.set_defaults(run=download_week)
    commands.add_parser("recuperar").set_defaults(run=recover)
    sub = commands.add_parser("validar-csv")
    sub.add_argument("--archivo")
    sub.set_defaults(run=validate)
    arguments = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        arguments.run(arguments)
    except Exception as error:
        raise SystemExit(safe_report(error)) from None


if __name__ == "__main__":
    main()
