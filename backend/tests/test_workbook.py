from base64 import b64encode
from datetime import date

import pytest

from app.services.workbook import WorkbookUnavailable, read_workbook
from ml.cli import main

CUTOFF = date(2026, 11, 1)


@pytest.mark.parametrize("encoded", [True, False])
def test_loads_official_payments_with_proper_cutoff(tmp_path, encoded, make_workbook):
    path = tmp_path / "payments.xlsx"
    contract = ("CLI00001", "ABCDEF0001")
    rows = [
        (*contract, 1, date(2026, 10, 4), date(2026, 10, 10), None),
        (*contract, 2, date(2026, 10, 11), None, "Refinanciada"),
        (*contract, 3, date(2026, 10, 18), "No completada al 1 nov", None),
        (*contract, 4, date(2026, 10, 25), CUTOFF, None),
        (*contract, 5, date(2026, 11, 1), date(2026, 10, 30), None),
        (*contract, 6, date(2026, 11, 8), None, None),
    ]
    make_workbook(path, [*rows, rows[0]])
    if encoded:
        path.write_bytes(b"\xef\xbb\xbf" + b64encode(path.read_bytes()))

    history = read_workbook(path, CUTOFF)["CLI00001"]
    assert history.code == "ABCDEF0001"
    assert [(row.due_date, row.days_late) for row in history.payments] == [(date(2026, 10, 4), 6)]
    assert history.overdue_installments == 2
    assert history.oldest_days_overdue == 14
    assert history.next_due_date == date(2026, 11, 8)


def test_rejects_conflicting_unit_assignment_without_exposing_identifiers(tmp_path, make_workbook):
    path = tmp_path / "private.xlsx"
    make_workbook(
        path,
        [
            ("CLI00001", "ABCDEF0001", 1, CUTOFF, None, None),
            ("CLI00002", "ABCDEF0001", 1, CUTOFF, None, None),
        ],
    )
    with pytest.raises(WorkbookUnavailable, match="No se pudo leer") as raised:
        read_workbook(path, CUTOFF)
    assert "ABCDEF0001" not in str(raised.value)


def test_inspection_reports_failures_without_data_values(
    tmp_path, make_workbook, monkeypatch, capsys
):
    path = tmp_path / "millennium-cuotas-y-pagos-1nov.xlsx"
    make_workbook(path, [("CLI00001", "ABCDEF0001", 1, CUTOFF, "dato-privado", None)])
    monkeypatch.setenv("MILLENNIUM_PRIVATE_DIR", str(tmp_path))
    monkeypatch.delenv("MILLENNIUM_WORKBOOK_PATH", raising=False)
    with pytest.raises(SystemExit) as raised:
        main(["inspeccionar"])
    report = str(raised.value)
    assert "Fecha de pago no reconocida." in report and "workbook.py" in report
    output = report + capsys.readouterr().out
    assert "dato-privado" not in output and "ABCDEF0001" not in output
