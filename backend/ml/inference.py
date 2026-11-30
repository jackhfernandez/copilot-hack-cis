"""Nuevas predicciones con el modelo ya entrenado (sin reentrenar ni inventar datos).

Valida los archivos o el formulario, construye las variables con `build_features` (el mismo
código del entrenamiento) y puntúa. Un contrato sin información suficiente no recibe
probabilidad: se explica qué falta.
"""

import re
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, is_zipfile

import joblib
import numpy as np
import pandas as pd

from ml.data import INSTALLMENT_COLUMNS, load_installments
from ml.features import GPS_FEATURES, build_features
from ml.gps import COVERAGE_COLUMNS, DAILY_COLUMNS
from ml.policy import load_policy
from ml.scoring import build_records

PAYMENT_TEMPLATE = {
    "id_contrato": "id_contrato",
    "numero_cuota": "cuota",
    "fecha_vencimiento": "vencimiento",
    "fecha_primer_pago": "primer_pago",
    "fecha_completada": "completada",
    "refinanciada": "refinanciada",
}
GPS_TEMPLATE = [
    "id_contrato",
    "fecha",
    "estado",
    "km",
    "horas_activas",
    "km_nocturno",
    "excesos",
    "maniobras_bruscas",
]
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
MAX_BYTES = 8_000_000
MAX_UNCOMPRESSED = 80_000_000
MAX_ROWS = 100_000
MAX_ERRORS = 50
MIN_DUE = 2
STALE_DAYS = 14
MIN_FLEET = 30
YES = {"si", "sí", "1", "true", "verdadero", "x"}
NO = {"", "no", "0", "false", "falso"}


class InputError(Exception):
    """Entrada no utilizable. `problems` lista qué corregir."""

    def __init__(self, problems: list[str]):
        super().__init__(problems[0] if problems else "Entrada no válida.")
        self.problems = problems[:MAX_ERRORS]


def load_bundle(directory: Path) -> dict:
    """El modelo se carga solo desde la carpeta de resultados propia (nunca de una carga)."""
    path = directory / "modelo.joblib"
    if not path.is_file():
        raise InputError(["No hay un modelo entrenado. Ejecuta el entrenamiento primero."])
    bundle = joblib.load(path)
    if "background" not in bundle:
        raise InputError(["El modelo es de una versión anterior: vuelve a entrenar."])
    return bundle


def cutoff_range(bundle: dict, today: date | None = None) -> tuple[date, date]:
    start = date.fromisoformat(load_policy()["entrenamiento"]["inicio_gps"]) + timedelta(days=7)
    trained = date.fromisoformat(bundle["metadata"]["cutoff"])
    return start, max(today or date.today(), trained) + timedelta(days=14)


def read_table(name: str, content: bytes) -> pd.DataFrame:
    """CSV o Excel como texto, con límites de tamaño."""
    if not content:
        raise InputError([f"{name}: el archivo está vacío."])
    if len(content) > MAX_BYTES:
        raise InputError([f"{name}: supera {MAX_BYTES // 1_000_000} MB."])
    suffix = Path(name).suffix.lower()
    try:
        if suffix in (".xlsx", ".xlsm"):
            if not is_zipfile(BytesIO(content)):
                raise ValueError("no es un Excel")
            with ZipFile(BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > MAX_UNCOMPRESSED:
                    raise InputError([f"{name}: el Excel descomprimido es demasiado grande."])
            frame = pd.read_excel(BytesIO(content), dtype=object, nrows=MAX_ROWS + 1)
        elif suffix == ".csv":
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = content.decode("latin-1")
            first = text.split("\n", 1)[0]
            separator = ";" if first.count(";") > first.count(",") else ","
            from io import StringIO

            frame = pd.read_csv(
                StringIO(text), sep=separator, dtype=str, keep_default_na=False,
                nrows=MAX_ROWS + 1,
            )
        else:
            raise InputError([f"{name}: usa un archivo .csv o .xlsx."])
    except InputError:
        raise
    except Exception as error:
        raise InputError([f"{name}: no se pudo leer ({type(error).__name__})."]) from None
    if len(frame) > MAX_ROWS:
        raise InputError([f"{name}: más de {MAX_ROWS} filas."])
    frame.columns = [str(c).strip().lower() for c in frame.columns]
    return frame.dropna(how="all").reset_index(drop=True)


def _text(value) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NaT:
        return ""
    return str(value).strip()


def _date(value) -> pd.Timestamp | None:
    """Fecha ISO (aaaa-mm-dd) o dd/mm/aaaa; vacío -> None; otro formato -> error."""
    if isinstance(value, datetime | date):
        return None if pd.isna(value) else pd.Timestamp(value).normalize()
    text = _text(value)
    if not text:
        return None
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return pd.Timestamp(datetime.strptime(text, pattern)).normalize()
        except ValueError:
            continue
    raise ValueError("fecha no reconocida (usa aaaa-mm-dd o dd/mm/aaaa)")


def _number(value, low: float, high: float) -> float:
    text = _text(value).replace(",", ".")
    if not text:
        raise ValueError("falta el valor")
    number = float(text)
    if not low <= number <= high:
        raise ValueError(f"debe estar entre {low:g} y {high:g}")
    return number


def parse_installments(frame: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    missing = [c for c in PAYMENT_TEMPLATE if c not in frame.columns]
    if missing:
        raise InputError([f"Faltan columnas en las cuotas: {', '.join(missing)}."])
    if frame.empty:
        raise InputError(["El archivo de cuotas no tiene filas."])
    rows, problems, warnings = [], [], []
    for position, record in enumerate(frame.to_dict("records"), 2):
        item = {}
        for source, target in PAYMENT_TEMPLATE.items():
            value = record[source]
            try:
                if target == "id_contrato":
                    text = _text(value).upper()
                    if not ID_PATTERN.fullmatch(text):
                        raise ValueError("identificador vacío o con caracteres no permitidos")
                    item[target] = text
                elif target == "cuota":
                    number = _number(value, 1, 2000)
                    if number != int(number):
                        raise ValueError("debe ser un entero")
                    item[target] = int(number)
                elif target == "refinanciada":
                    text = _text(value).lower()
                    if text not in YES | NO:
                        raise ValueError("usa si o no")
                    item[target] = text in YES
                else:
                    item[target] = _date(value)
                    if target == "vencimiento" and item[target] is None:
                        raise ValueError("falta la fecha de vencimiento")
            except (ValueError, OverflowError) as error:
                problems.append(f"Fila {position}, {source}: {error}.")
        if len(item) == len(PAYMENT_TEMPLATE):
            first, done = item["primer_pago"], item["completada"]
            if first is not None and done is not None and first > done:
                problems.append(f"Fila {position}: el primer pago es posterior a la completada.")
            if item["refinanciada"] and done is not None:
                problems.append(f"Fila {position}: una cuota refinanciada no puede completarse.")
            rows.append(item)
    if problems:
        raise InputError(problems)
    result = pd.DataFrame(rows)
    duplicated = int(result.duplicated().sum())
    if duplicated:
        warnings.append(f"{duplicated} filas repetidas idénticas se ignoraron.")
        result = result.drop_duplicates()
    conflict = result[result.duplicated(["id_contrato", "cuota"], keep=False)]
    if len(conflict):
        raise InputError(
            [
                f"Contrato {c}, cuota {n}: aparece con datos distintos."
                for c, n in conflict[["id_contrato", "cuota"]].drop_duplicates().itertuples(
                    index=False
                )
            ]
        )
    for column in ("vencimiento", "completada", "primer_pago"):
        result[column] = pd.to_datetime(result[column])
    result = result[[*INSTALLMENT_COLUMNS, "primer_pago"]]
    return result.sort_values(["id_contrato", "vencimiento", "cuota"], ignore_index=True), warnings


def read_installment_file(name: str, content: bytes) -> tuple[pd.DataFrame, list[str]]:
    """Acepta la plantilla propia o el Excel oficial de cuotas y pagos."""
    if Path(name).suffix.lower() == ".xlsx" and is_zipfile(BytesIO(content)):
        with ZipFile(BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNCOMPRESSED:
                raise InputError([f"{name}: el Excel descomprimido es demasiado grande."])
        from openpyxl import load_workbook

        from app.services.workbook import SHEET

        try:
            book = load_workbook(BytesIO(content), read_only=True)
            official = SHEET in book.sheetnames
            book.close()
        except Exception:
            raise InputError([f"{name}: no se pudo abrir el Excel."]) from None
        if official:
            import tempfile

            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "cuotas.xlsx"
                path.write_bytes(content)
                try:
                    # Los códigos de unidad se descartan: no se necesitan para predecir.
                    installments, _ = load_installments(path)
                except Exception as error:
                    raise InputError([f"{name}: {error}"]) from None
            return installments, ["Se leyó el formato oficial de cuotas y pagos."]
    return parse_installments(read_table(name, content))


def parse_gps(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(actividad diaria, días consultados). Un día «sin señal» no genera actividad."""
    missing = [c for c in GPS_TEMPLATE if c not in frame.columns]
    if missing:
        raise InputError([f"Faltan columnas en el GPS: {', '.join(missing)}."])
    activity, coverage, problems, seen = [], [], [], set()
    for position, record in enumerate(frame.to_dict("records"), 2):
        try:
            contract = _text(record["id_contrato"]).upper()
            if not ID_PATTERN.fullmatch(contract):
                raise ValueError("identificador no válido")
            day = _date(record["fecha"])
            if day is None:
                raise ValueError("falta la fecha")
            if (contract, day) in seen:
                raise ValueError("día repetido para el contrato")
            seen.add((contract, day))
            state = _text(record["estado"]).lower()
            if state not in ("reportado", "sin señal", "sin senal"):
                raise ValueError("estado debe ser «reportado» o «sin señal»")
            coverage.append((contract, day))
            if state != "reportado":
                if any(_text(record[c]) for c in GPS_TEMPLATE[3:]):
                    raise ValueError("un día sin señal no puede traer valores")
                continue
            km = _number(record["km"], 0, 1500)
            night = _number(record["km_nocturno"], 0, 1500)
            if night > km + 0.5:
                raise ValueError("km_nocturno supera a km")
            hours = _number(record["horas_activas"], 0, 24)
            activity.append(
                {
                    "id_contrato": contract,
                    "fecha": day,
                    "puntos": 0,
                    "km": km,
                    "horas_activas": int(hours),
                    "km_noche": night,
                    "excesos": _number(record["excesos"], 0, 100_000),
                    "bruscos": _number(record["maniobras_bruscas"], 0, 100_000),
                    "movimiento": hours > 0 or km > 0,
                }
            )
        except (ValueError, OverflowError) as error:
            problems.append(f"GPS fila {position}: {error}.")
    if problems:
        raise InputError(problems)
    daily = pd.DataFrame(activity, columns=DAILY_COLUMNS)
    queried = pd.DataFrame(coverage, columns=COVERAGE_COLUMNS)
    daily["fecha"] = pd.to_datetime(daily.fecha)
    queried["fecha"] = pd.to_datetime(queried.fecha)
    daily["movimiento"] = daily.movimiento.astype(bool)
    return daily, queried


def empty_gps() -> tuple[pd.DataFrame, pd.DataFrame]:
    return parse_gps(pd.DataFrame(columns=GPS_TEMPLATE))


def predict(
    bundle: dict,
    installments: pd.DataFrame,
    cutoff: date,
    gps: tuple[pd.DataFrame, pd.DataFrame] | None = None,
    policy: dict | None = None,
    today: date | None = None,
) -> dict:
    """Puntúa los contratos con información suficiente al corte pedido."""
    policy = policy or load_policy()
    rules = bundle["rules"]
    columns = bundle["columns"]
    low, high = cutoff_range(bundle, today)
    if not low <= cutoff <= high:
        raise InputError([f"La fecha de corte debe estar entre {low} y {high}."])
    moment = pd.Timestamp(cutoff)
    warnings = []
    trained = date.fromisoformat(bundle["metadata"]["cutoff"])
    if cutoff < trained:
        warnings.append(
            f"El corte es anterior al del entrenamiento ({trained}): el modelo aprendió con "
            "datos posteriores, así que no sirve para medir aciertos."
        )
    if (cutoff - trained).days > 28:
        warnings.append("El modelo tiene más de 4 semanas de antigüedad: conviene reentrenar.")
    installments = installments.copy()
    future = 0
    for column in ("completada", "primer_pago"):
        if column not in installments:
            installments[column] = pd.NaT
        later = installments[column] >= moment
        future += int(later.sum())
        installments.loc[later, column] = pd.NaT
    if future:
        warnings.append(f"{future} fechas de pago desde el corte se ignoraron (aún no ocurren).")
    activity, queried = gps if gps is not None else empty_gps()
    ahead = int((queried.fecha >= moment).sum())
    if ahead:
        warnings.append(f"{ahead} días de GPS desde el corte se ignoraron.")
    activity = activity[activity.fecha < moment]
    queried = queried[queried.fecha < moment]
    uses_gps = any(c in GPS_FEATURES for c in columns)
    with_gps = set(queried[queried.fecha >= moment - pd.Timedelta(days=28)].id_contrato)
    unknown = set(queried.id_contrato) - set(installments.id_contrato)
    if unknown:
        warnings.append(f"GPS de {len(unknown)} contratos sin cuotas: se ignoró.")

    insufficient, usable = [], []
    for contract, group in installments.groupby("id_contrato"):
        valid = group[~group.refinanciada]
        due = valid[valid.vencimiento < moment]
        reasons = []
        if len(due) < MIN_DUE:
            reasons.append(
                f"Se necesitan al menos {MIN_DUE} cuotas vencidas antes del corte "
                f"(hay {len(due)})."
            )
        elif (
            group.vencimiento.max() < moment - pd.Timedelta(days=STALE_DAYS)
            and not due.completada.isna().any()
        ):
            reasons.append(
                f"La última cuota venció hace más de {STALE_DAYS} días y no hay saldo abierto: "
                "faltan las cuotas recientes o el contrato terminó."
            )
        if uses_gps and contract not in with_gps:
            reasons.append("El modelo usa GPS y faltan días consultados en las últimas 4 semanas.")
        if reasons:
            insufficient.append({"id_contrato": contract, "reasons": reasons})
        else:
            usable.append(contract)
    records = []
    if usable:
        # Como en el entrenamiento, las variables se calculan para toda la cartera cargada
        # (la mediana de la flota incluye a todos) y luego se puntúan los contratos válidos.
        everyone = sorted(installments.id_contrato.unique())
        snapshots = pd.DataFrame({"id_contrato": everyone, "fecha_corte": moment})
        features = build_features(snapshots, installments, activity, queried, rules)
        if len(everyone) < MIN_FLEET:
            # La comparación con la flota no es representativa con tan pocos vehículos.
            features["km_relativo_flota"] = np.nan
        now = features[features.index.get_level_values("id_contrato").isin(usable)]
        subset = installments[installments.id_contrato.isin(usable)]
        alternatives = pd.DataFrame(
            {
                name: model.predict_proba(now[columns])[:, 1]
                for name, model in bundle["alternatives"]
            },
            index=now.index,
        )
        alternatives["operativo"] = bundle["model"].predict_proba(now[columns])[:, 1]
        eligible = int((now.dias_atraso_actual < rules.delay_days).sum())
        records, _, _ = build_records(
            bundle["model"],
            columns,
            now,
            bundle["background"],
            subset,
            activity,
            queried,
            cutoff,
            rules,
            policy,
            alternatives,
            priority_threshold=None if eligible >= 20 else bundle["priority_threshold"],
        )
        if eligible < 20:
            warnings.append(
                "Lote pequeño: la alerta compara con el umbral de la cartera de entrenamiento "
                f"({bundle['priority_threshold']:.1%})."
            )
    return {
        "cutoff": cutoff.isoformat(),
        "model": bundle["name"],
        "trained_cutoff": trained.isoformat(),
        "uses_gps": uses_gps,
        "records": records,
        "insufficient": insufficient,
        "warnings": warnings,
        "contracts": int(installments.id_contrato.nunique()),
    }
