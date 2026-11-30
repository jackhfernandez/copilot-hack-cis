import pytest
from openpyxl import Workbook

from app.services.workbook import COLUMNS, SHEET
from ml.pipeline import run_pipeline
from ml.synthetic import DEMO_CUTOFF, generate
from ml.train import CANDIDATES

FAST = [item for item in CANDIDATES if item.name in ("logistica_c0.1", "hist_d2", "catboost_d3")]


@pytest.fixture(autouse=True)
def isolated_private_dir(tmp_path, monkeypatch):
    """Ninguna prueba puede leer la carpeta privada real del equipo."""
    monkeypatch.delenv("MILLENNIUM_PRIVATE_DIR", raising=False)
    monkeypatch.setenv("MILLENNIUM_DATA_DIR", str(tmp_path / "sin-datos"))


@pytest.fixture
def make_workbook():
    def write(path, rows):
        book = Workbook()
        try:
            book.active.title = SHEET
            book.active.append(COLUMNS)
            for row in rows:
                book.active.append(row)
            book.save(path)
        finally:
            book.close()

    return write


@pytest.fixture(scope="session")
def demo_run(tmp_path_factory):
    """Recorrido completo del pipeline con una cartera sintética pequeña."""
    output = tmp_path_factory.mktemp("demo")
    installments = generate(output / "gps", contracts=160)
    metrics = run_pipeline(
        installments,
        output / "gps",
        output,
        cutoff=DEMO_CUTOFF,
        source="simulado",
        allow_derived=True,
        candidates=FAST,
        log=lambda _: None,
    )
    return output, installments, metrics
