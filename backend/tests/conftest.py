import pytest
from openpyxl import Workbook

from app.services.workbook import COLUMNS, SHEET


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
