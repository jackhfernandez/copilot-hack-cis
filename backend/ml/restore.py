"""Recupera los respaldos de la carpeta privada sin sobrescribir nada existente."""

import zipfile
from pathlib import Path

# respaldo -> subcarpeta destino
BACKUPS = {
    "respaldo_gps.zip": ".",
    "millennium_resultados_provisional.zip": "respaldo_kaggle",
}


def restore(directory: Path) -> dict[str, dict[str, int] | None]:
    """Extrae solo los archivos que faltan; los originales quedan intactos."""
    summary: dict[str, dict[str, int] | None] = {}
    for name, folder in BACKUPS.items():
        source = directory / name
        if not source.is_file():
            summary[name] = None
            continue
        target = (directory / folder).resolve()
        added = kept = 0
        with zipfile.ZipFile(source) as archive:
            for entry in archive.infolist():
                path = (target / entry.filename).resolve()
                if not path.is_relative_to(target):
                    raise ValueError(f"{name}: contiene rutas fuera de la carpeta de destino.")
                if entry.is_dir():
                    continue
                if path.exists():
                    kept += 1
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as file:
                    file.write(archive.read(entry))
                added += 1
        summary[name] = {"added": added, "kept": kept}
    return summary
