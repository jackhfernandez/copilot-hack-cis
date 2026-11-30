"""Read the challenge's private installment workbook without exposing device codes."""

from base64 import b64decode
from binascii import Error as Base64Error
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from string import ascii_letters, digits
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, is_zipfile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.schemas import PaymentObservation

SHEET = "Cuotas y pagos"
COLUMNS = (
    "Código de cliente",
    "Código de unidad (API)",
    "N° de cuota",
    "Fecha esperada de pago",
    "Fecha en que se completó",
    "Comentario",
)
# Columna opcional: permite saber qué pagos parciales ya se conocían en cada corte.
FIRST_PAYMENT = "Fecha del primer pago"


class WorkbookUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Installment:
    code: str
    due_date: date
    completed: date | None
    refinanced: bool
    first_payment: date | None = None


@dataclass(frozen=True)
class PaymentHistory:
    code: str
    next_due_date: date | None
    payments: tuple[PaymentObservation, ...]
    overdue_installments: int
    oldest_days_overdue: int


READ_ERRORS = (OSError, ValueError, BadZipFile, InvalidFileException, KeyError, ParseError)
UNREADABLE = "No se pudo leer el Excel de cuotas y pagos. Revisa el archivo y su formato."


def read_workbook(path: Path, cutoff: date) -> dict[str, PaymentHistory]:
    try:
        stat = path.stat()
        return _read_workbook(path, cutoff, stat.st_mtime_ns, stat.st_size)
    except READ_ERRORS as error:
        raise WorkbookUnavailable(UNREADABLE) from error


def read_installments(path: Path) -> dict[str, dict[int, Installment]]:
    try:
        return _read_rows(path)
    except READ_ERRORS as error:
        raise WorkbookUnavailable(UNREADABLE) from error


@lru_cache(maxsize=2)
def _read_workbook(
    path: Path, cutoff: date, _modified: int, _size: int
) -> dict[str, PaymentHistory]:
    return {contract: _history(rows, cutoff) for contract, rows in _read_rows(path).items()}


def _read_rows(path: Path) -> dict[str, dict[int, Installment]]:
    with path.open("rb") as file:
        # The supplied .xlsx may arrive as UTF-8 BOM + Base64 instead of a binary ZIP.
        binary = is_zipfile(file)
        file.seek(0)
        stream = file if binary else BytesIO(_decode_workbook(file.read()))
        workbook = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            rows = workbook[SHEET].values
            headers = next(rows, ())
            indices = [headers.index(name) for name in COLUMNS]
            first = headers.index(FIRST_PAYMENT) if FIRST_PAYMENT in headers else None
            return _parse_rows(rows, indices, first)
        finally:
            workbook.close()


def _decode_workbook(data: bytes) -> bytes:
    try:
        return b64decode("".join(data.decode("utf-8-sig").split()), validate=True)
    except Base64Error as error:
        raise ValueError("El archivo no contiene un Excel válido.") from error


def _parse_rows(
    rows: Iterable[tuple[object, ...]], indices: list[int], first: int | None = None
) -> dict[str, dict[int, Installment]]:
    contracts: dict[str, dict[int, Installment]] = defaultdict(dict)
    unit_owner: dict[str, str] = {}
    for row in rows:
        if all(value is None for value in row):
            continue
        contract, code, number, due, completed, note = (row[index] for index in indices)
        if (
            not isinstance(contract, str)
            or not contract
            or not isinstance(code, str)
            or len(code) != 10
            or not all(char in ascii_letters for char in code[:6])
            or not all(char in digits for char in code[6:])
            or type(number) is not int
            or not isinstance(due, date)
        ):
            raise ValueError("La cuota no tiene identificadores o vencimiento válidos.")
        if isinstance(completed, datetime):
            completed = completed.date()
        if not isinstance(completed, date):
            if completed is not None and completed != "No completada al 1 nov":
                raise ValueError("Fecha de pago no reconocida.")
            completed = None
        if isinstance(due, datetime):
            due = due.date()
        paid = None if first is None else row[first]
        if isinstance(paid, datetime):
            paid = paid.date()
        installment = Installment(
            code,
            due,
            completed,
            note == "Refinanciada",
            paid if isinstance(paid, date) else None,
        )
        history = contracts[contract]
        if unit_owner.setdefault(code, contract) != contract:
            raise ValueError("La unidad está asociada a más de un contrato.")
        if history and next(iter(history.values())).code != code:
            raise ValueError("El contrato tiene más de una unidad.")
        if history.setdefault(number, installment) != installment:
            raise ValueError("Hay cuotas duplicadas con datos distintos.")
    return contracts


def _history(installments: dict[int, Installment], cutoff: date) -> PaymentHistory:
    payments = []
    overdue = []
    upcoming = []
    for row in sorted(installments.values(), key=lambda item: item.due_date):
        if row.refinanced:
            continue
        completed_by_cutoff = row.completed is not None and row.completed < cutoff
        if row.due_date < cutoff:
            if row.completed is not None and completed_by_cutoff:
                payments.append(
                    PaymentObservation(
                        due_date=row.due_date, days_late=max(0, (row.completed - row.due_date).days)
                    )
                )
            else:
                overdue.append((cutoff - row.due_date).days)
        elif not completed_by_cutoff:
            upcoming.append(row.due_date)
    return PaymentHistory(
        code=next(iter(installments.values())).code,
        next_due_date=min(upcoming, default=None),
        payments=tuple(payments),
        overdue_installments=len(overdue),
        oldest_days_overdue=max(overdue, default=0),
    )
