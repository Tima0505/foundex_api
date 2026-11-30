"""Фикстуры и запись результатов тестов в документацию.

Отчёты создаются библиотеками:
* pytest-html  -> reports/report.html (колонки «Тип» и «Что проверяется» добавлены хуками ниже);
* python-docx  -> reports/test_report.docx (таблица по каждому тесту, сводка, ошибки).
"""
import platform
import time
from datetime import datetime
from pathlib import Path

import fastapi
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from fastapi.testclient import TestClient

from app.main import Store, app, get_rates_client, get_store

REPORT_DOCX = Path(__file__).resolve().parent.parent / "reports" / "test_report.docx"
GROUPS = {
    "TestList": "LIST /startups",
    "TestDetail": "DETAIL /startups/{id}",
    "TestCreate": "Создание",
    "TestUpdateDelete": "Изменение и удаление",
    "TestServerErrors": "Серверные ошибки",
    "TestRatesClient": "Клиент курсов валют",
}


# ----------------------------------------------------------------- фикстуры
class FakeRates:
    """Подменяет внешний сервис курсов: тесты не ходят в интернет."""

    SUPPORTED = {"KGS", "RUB", "EUR", "KZT", "USD"}

    def __init__(self, error=None):
        self.error = error

    def usd_to(self, currency):
        if self.error:
            raise self.error
        return {"KGS": 87.5, "RUB": 90.0, "EUR": 0.92, "KZT": 480.0, "USD": 1.0}[currency]


@pytest.fixture
def store():
    return Store()


@pytest.fixture
def rates():
    return FakeRates()


@pytest.fixture
def client(store, rates):
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_rates_client] = lambda: rates
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


# ----------------------------------------------------------------- сбор результатов
RESULTS = []
_START = {}


def _kind(item):
    if item.get_closest_marker("negative"):
        return "Негативный"
    if item.get_closest_marker("positive"):
        return "Позитивный"
    return "—"


def _doc(item):
    doc = getattr(item.obj, "__doc__", None) or ""
    return doc.strip().splitlines()[0] if doc.strip() else ""


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    report.kind = _kind(item)
    report.description = _doc(item)
    cls = item.cls.__name__ if item.cls else ""
    finished = report.when == "call" or (report.when == "setup" and report.outcome != "passed")
    if finished:
        status = {"passed": "PASSED", "failed": "FAILED", "skipped": "SKIPPED"}[report.outcome]
        if report.when == "setup" and report.outcome == "failed":
            status = "ERROR"
        RESULTS.append({
            "group": GROUPS.get(cls, cls),
            "name": item.name,
            "kind": report.kind,
            "doc": report.description,
            "status": status,
            "time": report.duration,
            "details": report.longreprtext if report.outcome == "failed" else "",
        })


def pytest_sessionstart(session):
    _START["t"] = time.perf_counter()
    RESULTS.clear()


def pytest_sessionfinish(session, exitstatus):
    if RESULTS:
        write_docx(RESULTS, REPORT_DOCX, time.perf_counter() - _START.get("t", time.perf_counter()))


# ----------------------------------------------------------------- pytest-html
def pytest_html_report_title(report):
    report.title = "FOUNDEX API: отчёт о тестировании"


def pytest_html_results_table_header(cells):
    cells.insert(1, "<th>Тип</th>")
    cells.insert(2, "<th>Что проверяется</th>")


def pytest_html_results_table_row(report, cells):
    cells.insert(1, f"<td>{getattr(report, 'kind', '')}</td>")
    cells.insert(2, f"<td>{getattr(report, 'description', '')}</td>")


def pytest_configure(config):
    if hasattr(config, "stash"):
        try:
            from pytest_metadata.plugin import metadata_key
            config.stash[metadata_key]["Проект"] = "FOUNDEX API"
            config.stash[metadata_key]["FastAPI"] = fastapi.__version__
        except Exception:
            pass


# ----------------------------------------------------------------- python-docx
COLORS = {"PASSED": RGBColor(0x1E, 0x8E, 0x3E), "FAILED": RGBColor(0xC6, 0x28, 0x28),
          "ERROR": RGBColor(0xC6, 0x28, 0x28), "SKIPPED": RGBColor(0x88, 0x88, 0x88)}


def _shade(cell, color):
    shd = OxmlElement("w:shd"); shd.set(qn("w:val"), "clear"); shd.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shd)


def _table(doc, headers, rows, widths, size=9):
    t = doc.add_table(rows=1, cols=len(headers)); t.style = "Table Grid"; t.autofit = False
    for i, h in enumerate(headers):
        c = t.rows[0].cells[i]; c.text = h; _shade(c, "DCE6F0"); c.paragraphs[0].runs[0].bold = True
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = str(v)
            for r in cells[i].paragraphs[0].runs:
                r.font.size = Pt(size)
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); t._tbl.tblPr.append(lay)
    for col, w in zip(t._tbl.tblGrid.findall(qn("w:gridCol")), widths):
        col.set(qn("w:w"), str(int(w / 635)))
    for r in t.rows:
        for i, w in enumerate(widths):
            r.cells[i].width = w
    return t


def write_docx(results, path, duration):
    doc = Document()
    st = doc.styles["Normal"]; st.font.name = "Arial"; st.font.size = Pt(10.5)
    sec = doc.sections[0]; sec.left_margin = sec.right_margin = Cm(1.6)

    total = len(results)
    passed = sum(r["status"] == "PASSED" for r in results)
    bad = sum(r["status"] in ("FAILED", "ERROR") for r in results)
    pos = sum(r["kind"] == "Позитивный" for r in results)
    neg = sum(r["kind"] == "Негативный" for r in results)

    t = doc.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = t.add_run("FOUNDEX API: отчёт о тестировании"); r.bold = True; r.font.size = Pt(16)
    info = doc.add_paragraph()
    for k, v in [("Дата запуска: ", datetime.now().strftime("%d.%m.%Y %H:%M")),
                 ("Окружение: ", f"Python {platform.python_version()}, FastAPI {fastapi.__version__}, pytest {pytest.__version__}"),
                 ("Команда: ", "pytest"),
                 ("Время прогона: ", f"{duration:.2f} с"),
                 ("Тестов: ", f"{total} (позитивных {pos}, негативных {neg})")]:
        info.add_run(k).bold = True; info.add_run(v + "\n")
    info.add_run("Итог: ").bold = True
    v = info.add_run(f"{passed} из {total} пройдено" + (f", упало: {bad}" if bad else ""))
    v.bold = True; v.font.color.rgb = COLORS["PASSED"] if not bad else COLORS["FAILED"]

    doc.add_paragraph().add_run("Сводка по разделам").bold = True
    groups = list(dict.fromkeys(r["group"] for r in results))
    rows = []
    for g in groups:
        rs = [r for r in results if r["group"] == g]
        ok = sum(r["status"] == "PASSED" for r in rs)
        rows.append((g, len(rs), ok, len(rs) - ok))
    _table(doc, ["Раздел", "Тестов", "Пройдено", "Не пройдено"], rows, [Cm(6), Cm(3), Cm(3), Cm(3)], 10)

    doc.add_paragraph()
    doc.add_paragraph().add_run("Результаты по каждому тесту").bold = True
    rows = [(i, r["group"], r["kind"], r["name"], r["doc"], r["status"], f"{r['time']:.3f}")
            for i, r in enumerate(results, 1)]
    tbl = _table(doc, ["№", "Раздел", "Тип", "Тест", "Что проверяется", "Результат", "Время, с"], rows,
                 [Cm(0.8), Cm(2.6), Cm(2.1), Cm(4.0), Cm(5.0), Cm(1.9), Cm(1.4)], 8.5)
    for row, res in zip(tbl.rows[1:], results):
        run = row.cells[5].paragraphs[0].runs[0]
        run.bold = True; run.font.color.rgb = COLORS[res["status"]]

    problems = [r for r in results if r["status"] in ("FAILED", "ERROR")]
    if problems:
        doc.add_paragraph()
        doc.add_paragraph().add_run("Подробности ошибок").bold = True
        for r in problems:
            doc.add_paragraph().add_run(f"{r['group']}: {r['name']} ({r['status']})").bold = True
            par = doc.add_paragraph(r["details"].strip()[-1200:])
            for run in par.runs:
                run.font.name = "Courier New"; run.font.size = Pt(8)

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
