"""HET screen support: loan fields from the screen, hedge documentation, PDF report, the
HTTP endpoints, and the page's markup/script contract."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from services.het import documentation as docs
from services.het.contract import HETInputError
from services.het.engine import run_het, run_het_for_loan
from services.het.loan_inputs import loan_from_fields, loan_to_fields, read_loan_details

ROOT = Path(__file__).resolve().parents[3]
TC8 = ROOT / "examples" / "het" / "Loan_Details_TC008_SLLSL9S6.xlsx"
STATIC = ROOT / "frontend" / "static"


@pytest.fixture(scope="module")
def tc8():
    return run_het(TC8, "Regression Analysis")


# ── loan terms from the screen ──
def test_screen_loan_fields_round_trip_and_give_the_same_result(tc8):
    fields = loan_to_fields(read_loan_details(TC8))
    loan = loan_from_fields(json.loads(json.dumps(fields)))  # as the screen sends them
    assert loan.notional == 4500000 and loan.maturity_date == date(2027, 3, 31)
    res = run_het_for_loan(loan, "Regression Analysis")
    assert res.retrospective.ratio == pytest.approx(tc8.retrospective.ratio)
    assert res.regression.slope == pytest.approx(tc8.regression.slope)


def test_screen_loan_fields_are_checked():
    fields = loan_to_fields(read_loan_details(TC8))
    with pytest.raises(HETInputError) as err:
        loan_from_fields({**fields, "notional": "abc", "maturity_date": "", "extra": 1})
    issues = " | ".join(err.value.issues)
    assert "not a number" in issues and "maturity_date: required" in issues
    assert "unknown loan fields" in issues


# ── hedge documentation ──
def _template(path):
    """The SME's template workbook, built by its own script layout (placeholders only)."""
    wb = Workbook()
    ws = wb.active
    ws.title = docs.SHEET
    ws["A1"] = docs.TITLE
    ws.append(["Sl No.", "Particulars", "", "Description"])
    for no, particular, items in [
        (2, "Client name", [(None, "ABC")]),
        (8, "Date of designation of hedging relationship", [(None, "dd-mm-yyyy")]),
        (9, "Exposure element to be tested", [(None, "Spot/Forward")]),
        (
            10,
            docs._HI,
            [
                ("Hedged Item Position (Cashflow to be paid or received)", "Pay/Receive"),
                ("Currency", "XXX"),
            ],
        ),
        (12, docs._EA, [("Basis of testing", "Cumulative / Periodic")]),
        (15, "Hedge Documentation Prepared by:", [(None, "")]),
    ]:
        for i, (label, text) in enumerate(items):
            ws.append([no if i == 0 else None, particular if i == 0 else None, label, text])
    wb.save(path)
    return path


def test_template_placeholders_give_the_defaults(tmp_path):
    assert docs.read_documentation_workbook(_template(tmp_path / "t.xlsx")) == docs.defaults()


def test_documentation_sheet_round_trip(tc8, tmp_path):
    values = {
        "client_name": "Acme",
        "hin_trade_date": "2026-02-20",
        "doc_date": "31-03-2026",
        "retro_frequency": "Monthly",
        "hi_position": "Receive",
    }
    wb = Workbook()
    docs.write_documentation_sheet(wb, values, tc8)
    wb.save(tmp_path / "hs.xlsx")
    assert docs.read_documentation_workbook(tmp_path / "hs.xlsx") == docs.clean(values)


def test_documentation_values_are_checked():
    with pytest.raises(HETInputError) as err:
        docs.clean({"hedge_type": "Speculative", "doc_date": "soon", "nope": 1})
    text = " | ".join(err.value.issues)
    assert "unknown documentation fields" in text and "not a date" in text
    assert "is not one of" in text


def test_report_rows_take_terms_from_the_run(tc8):
    rows = {no: items for no, _, items in docs.report_rows({"optima_id": "IGNORED"}, tc8)}
    assert [no for no in rows] == list(range(1, 19))
    assert rows[1] == [(None, "SLLSL9S6")]  # auto: the run decides, not the sender
    assert rows[8] == [(None, "28-02-2026")]
    hin = dict(rows[11])
    assert hin["Direction"] == "Pay fixed / Receive floating"
    assert hin["Fixed Rate (Pay)"] == "10%" and hin["Notional"] == "4,500,000"
    assert dict(rows[12])["Method of Testing"] == (
        "Critical Term Matching (CTM), Dollar Offset (DO), Regression Analysis (RA)"
    )


def test_workbook_gets_the_hedge_summary_sheet(tc8, tmp_path):
    from services.het.workbook import write_het_workbook

    path = write_het_workbook(tc8, tmp_path / "het.xlsx", documentation={"client_name": "Acme"})
    wb = load_workbook(path)
    assert wb.sheetnames[-2:] == [docs.SHEET, "Notes"]
    assert wb[docs.SHEET]["D4"].value == "Acme"


# ── PDF report ──
def _pdf_text(path):
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True
    ).stdout


def test_pdf_report(tc8, tmp_path):
    pytest.importorskip("fpdf")
    from services.het.pdf_report import ReportError, write_het_pdf

    path = write_het_pdf(
        tc8, {"client_name": "Acme Industries", "prepared_by": "A. Analyst"}, tmp_path / "het.pdf"
    )
    assert path.read_bytes()[:5] == b"%PDF-"
    with pytest.raises(ReportError):
        write_het_pdf(tc8, None, path)  # not overwritten
    try:
        text = _pdf_text(path)
    except (FileNotFoundError, subprocess.CalledProcessError):
        pytest.skip("pdftotext not available")
    for expected in (
        "Hedge Designation and Assessment Summary",
        "Acme Industries",
        "Part B",
        "88.04%",
        "100.00%",
        "highly effective",
        "Part C",
        "A. Analyst",
        "SLLSL9S6",
    ):
        assert expected in text, expected


def test_pdf_report_for_critical_terms_only(tmp_path):
    pytest.importorskip("fpdf")
    from services.het.pdf_report import write_het_pdf

    res = run_het(TC8, "Critical Terms Match")
    path = write_het_pdf(res, None, tmp_path / "ctm.pdf")
    try:
        text = _pdf_text(path)
    except (FileNotFoundError, subprocess.CalledProcessError):
        pytest.skip("pdftotext not available")
    assert "B1" in text and "B2" not in text and "B3" not in text


# ── HTTP endpoints ──
@pytest.fixture(scope="module")
def client():
    pytest.importorskip("fastapi")
    pytest.importorskip("multipart")
    from fastapi.testclient import TestClient

    from api.app import app

    return TestClient(app)


def _payload(method="Regression Analysis", **extra):
    return {
        "loan": loan_to_fields(read_loan_details(TC8)),
        "method": method,
        "designation_date": None,
        **extra,
    }


def test_api_options_and_workbook_reads(client, tc8, tmp_path):
    opts = client.get("/api/v1/het/options").json()
    assert list(opts["methods"]) == ["Critical Terms Match", "Dollar Offset", "Regression Analysis"]
    assert {f["key"] for f in opts["documentation_fields"]} == set(docs.BY_KEY)
    with TC8.open("rb") as fh:
        r = client.post("/api/v1/het/loan-workbook", files={"file": (TC8.name, fh)})
    assert r.status_code == 200 and r.json()["loan"]["optima_id"] == "SLLSL9S6"
    r = client.post("/api/v1/het/loan-workbook", files={"file": ("x.xlsx", b"not excel")})
    assert r.status_code == 422
    with _template(tmp_path / "t.xlsx").open("rb") as fh:
        r = client.post("/api/v1/het/documentation-workbook", files={"file": ("t.xlsx", fh)})
    assert r.status_code == 200 and r.json()["documentation"]["retro_basis"] == "Cumulative"
    r = client.get("/api/v1/het/irs-trade", params={"optima_id": "SLLSL9S6"})
    assert r.json()["test_case"] == "TC008" and r.json()["terms"]["fixed_rate_percent"] == 10.0
    assert client.get("/api/v1/het/irs-trade", params={"optima_id": "NOPE"}).status_code == 404


def test_api_run_matches_the_engine(client, tc8):
    r = client.post("/api/v1/het/run", data={"payload": json.dumps(_payload())})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["test_case"] == "TC008" and body["steps_run"] == tc8.steps_run
    assert body["retrospective"]["ratio"] == pytest.approx(tc8.retrospective.ratio)
    assert body["regression"]["slope"] == pytest.approx(tc8.regression.slope)
    assert body["valuations"]["actual"]["clean"] == pytest.approx(tc8.actual.clean)
    assert list(body["schedules"]) == [
        "hedging_instrument",
        "hi_plus5",
        "hi_minus5",
        "hypo",
        "hypo_plus5",
        "hypo_minus5",
    ]
    assert body["documentation_auto"]["optima_id"] == "SLLSL9S6"
    assert body["overall_effective"] is True
    assert body["files"]["excel"] == "HET_TC008_SLLSL9S6_2026-03-31.xlsx"


def test_api_run_reports_every_problem(client):
    bad = _payload()
    bad["loan"]["notional"] = "abc"
    bad["loan"]["maturity_date"] = None
    r = client.post("/api/v1/het/run", data={"payload": json.dumps(bad)})
    assert r.status_code == 422
    issues = r.json()["detail"]["issues"]
    assert len(issues) == 2
    r = client.post("/api/v1/het/run", data={"payload": json.dumps(_payload("Foo"))})
    assert r.status_code == 422
    r = client.post("/api/v1/het/run", data={"payload": "{"})
    assert r.status_code == 422


def test_api_reports(client):
    payload = _payload(documentation={"client_name": "Acme"})
    r = client.post("/api/v1/het/report", data={"payload": json.dumps(payload)})
    assert r.status_code == 200
    assert 'filename="HET_TC008_SLLSL9S6_2026-03-31.xlsx"' in r.headers["content-disposition"]
    pytest.importorskip("fpdf")
    r = client.post("/api/v1/het/report/pdf", data={"payload": json.dumps(payload)})
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    bad = _payload(documentation={"hedge_type": "Speculative"})
    assert (
        client.post("/api/v1/het/report/pdf", data={"payload": json.dumps(bad)}).status_code == 422
    )


def test_api_run_with_an_uploaded_irs_workbook(client):
    wb = ROOT / "examples" / "irs" / "Optima_IRS_Test_Case_Inputs_v4.xlsx"
    with wb.open("rb") as fh:
        r = client.post(
            "/api/v1/het/run",
            data={"payload": json.dumps(_payload())},
            files={"irs_workbook": ("my_irs.xlsx", fh)},
        )
    assert r.status_code == 200 and r.json()["irs_source"] == "my_irs.xlsx"


# ── page markup and script ──
def test_page_markup_and_script_agree():
    html = (STATIC / "optima.html").read_text(encoding="utf-8")
    js = (STATIC / "modules" / "het.js").read_text(encoding="utf-8")
    assert '<script src="/static/modules/het.js"></script>' in html
    assert '<link rel="stylesheet" href="/static/css/het.css" />' in html
    assert 'data-module="het"' in html
    assert "window.OptimaHET.open()" in (STATIC / "optima_core.js").read_text(encoding="utf-8")
    ids = {
        i
        for i in re.findall(r"\$h\('([a-z0-9-]+)'\)", js)
        if not i.startswith(("het-loan-", "het-doc-"))
    }  # loan/doc fields: built by het.js
    ids |= {"het-loan-grid", "het-loan-file", "het-loan-status", "het-doc-form", "het-doc-file"}
    dynamic = {"het-reg-chart"}  # created by het.js itself
    missing = sorted(i for i in ids - dynamic if f'id="{i}"' not in html)
    assert not missing, missing
    for tab in re.findall(r'data-het-tab="([a-z-]+)"', html):
        assert f'id="{tab}"' in html
    for sub in re.findall(r'data-het-sub="([a-z-]+)"', html):
        assert f'id="{sub}"' in html


def test_script_parses():
    node = (
        subprocess.run(["node", "--version"], capture_output=True, text=True)
        if sys.platform != "win32"
        else None
    )
    if not node or node.returncode != 0:
        pytest.skip("node not available")
    r = subprocess.run(
        [
            "node",
            "-e",
            "new Function(require('fs').readFileSync(process.argv[1],'utf8'))",
            str(STATIC / "modules" / "het.js"),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
