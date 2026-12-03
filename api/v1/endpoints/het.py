"""HET endpoints: HTTP wiring for the HET engine (services.het). No test logic here.

Every endpoint calls the same functions as ``scripts/run_het.py``:

* ``GET  /het/options``: methods, loan field choices, the hedge documentation fields.
* ``POST /het/loan-workbook``: a Loan Details workbook -> its loan fields (to fill the form).
* ``POST /het/documentation-workbook``: a workbook with a "Hedge Summary" sheet -> the
  documentation fields.
* ``GET  /het/irs-trade?optima_id=``: the IRS test case matched by Optima ID (read only).
* ``POST /het/run``: loan fields + method (+ designation date) -> ``run_het_for_loan`` ->
  the results as JSON (``services.het.serialize``).
* ``POST /het/report``: the same run -> the HET workbook (``write_het_workbook``), with the
  "Hedge Summary" sheet when documentation is sent.
* ``POST /het/report/pdf``: the same run -> the PDF report (``write_het_pdf``).

Requests that run the test are multipart: ``payload`` (JSON text: ``loan``, ``method``,
``designation_date``, ``documentation``) and, optionally, ``irs_workbook`` (an IRS input
workbook to use instead of the default test-case workbook).
"""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile

import price_irs_engine as engine
from core.exceptions.errors import PricingError
from market.market_data_layout import MARKET_DATA_ROOT
from services.het import documentation as docs
from services.het.contract import METHODS, HETInputError, HETResult
from services.het.engine import DEFAULT_IRS_WORKBOOK, EFFECTIVE_RANGE, run_het_for_loan
from services.het.loan_inputs import (
    LOAN_FIELDS,
    loan_from_fields,
    loan_to_fields,
    read_loan_details,
    read_method_rules,
)
from services.het.pdf_report import ReportError as PdfReportError
from services.het.pdf_report import write_het_pdf
from services.het.serialize import _json, result_to_dict, swap_terms
from services.het.valuation import find_trade_sheet
from services.het.workbook import ReportError, write_het_workbook
from services.irs_inputs.contract import InputValidationError

router = APIRouter()

# Tests point this at a temporary copy; the service always uses the canonical root.
market_root: Path = MARKET_DATA_ROOT

LOAN_CHOICES = {
    "currency": ["INR", "USD", "EUR", "GBP", "JPY"],
    "coupon_benchmark": ["INR OIS", "MIBOR", "SOFR", "ESTR", "SONIA", "TONA"],
    "repayment_frequency": ["Monthly", "Quarterly", "Semiannual", "Annual"],
    "drawdown_frequency": ["None", "Monthly", "Quarterly", "Semiannual", "Annual"],
    "day_count": ["ACT/360", "ACT/365", "30/360"],
    "arrear_advance": ["Arrear", "Advance"],
}


def _error(status: int, kind: str, message: str, issues: Optional[List[str]] = None):
    detail: Dict[str, Any] = {"error": kind, "message": message}
    if issues is not None:
        detail["issues"] = issues
    return HTTPException(status_code=status, detail=detail)


def _input_error(exc: HETInputError) -> HTTPException:
    return _error(
        422, "input_validation", f"{exc.source}: {len(exc.issues)} problem(s)", list(exc.issues)
    )


class _Upload:
    """An uploaded workbook written to a temporary folder (the readers take a path).

    The folder is removed with errors ignored: on Windows a file still held by another
    process (e.g. a virus scanner) cannot be deleted at once, and that must not fail
    the request."""

    def __init__(self, upload: UploadFile, content: bytes, default_name: str):
        self.tmp = tempfile.mkdtemp(prefix="optima_het_")
        name = Path(upload.filename or default_name).name or default_name
        self.path = Path(self.tmp) / name
        self.path.write_bytes(content)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def _parse_payload(payload: str) -> Dict[str, Any]:
    try:
        body = json.loads(payload)
    except (TypeError, ValueError) as exc:
        raise _error(422, "input_validation", f"payload is not JSON ({exc})")
    if not isinstance(body, dict):
        raise _error(422, "input_validation", "payload must be a JSON object")
    unknown = sorted(set(body) - {"loan", "method", "designation_date", "documentation"})
    if unknown:
        raise _error(422, "input_validation", f"unknown payload keys: {unknown}")
    return body


def _run(body: Dict[str, Any], irs_path: Optional[Path]) -> HETResult:
    issues = []
    method = body.get("method")
    if method not in METHODS:
        issues.append(f"method {method!r} is not one of {list(METHODS)}")
    designation = None
    if body.get("designation_date"):
        try:
            designation = date.fromisoformat(str(body["designation_date"]))
        except ValueError:
            issues.append(f"designation date {body['designation_date']!r} is not YYYY-MM-DD")
    if issues:
        raise _error(422, "input_validation", f"run: {len(issues)} problem(s)", issues)
    try:
        loan = loan_from_fields(body.get("loan") or {}, source="loan details (screen)")
        return run_het_for_loan(
            loan,
            method,
            irs_path or DEFAULT_IRS_WORKBOOK,
            designation,
            market_root,
            ["Loan details entered on the HET screen."],
        )
    except HETInputError as exc:
        raise _input_error(exc)
    except InputValidationError as exc:
        raise _error(
            422, "input_validation", f"{exc.source}: {len(exc.issues)} problem(s)", list(exc.issues)
        )
    except engine.MarketDataResolutionError as exc:
        raise _error(422, "market_data", str(exc))
    except PricingError as exc:
        raise _error(400, "pricing", str(exc))
    except ValueError as exc:  # an engine consistency check
        raise _error(400, "pricing", str(exc))


async def _run_request(payload: str, irs_workbook: Optional[UploadFile]):
    body = _parse_payload(payload)
    upload = None
    try:
        if irs_workbook is not None:
            upload = _Upload(irs_workbook, await irs_workbook.read(), "irs_inputs.xlsx")
        res = _run(body, upload.path if upload else None)
    finally:
        if upload:
            upload.close()
    source = irs_workbook.filename if irs_workbook is not None else DEFAULT_IRS_WORKBOOK.name
    return body, res, source


def _documentation(body: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if body.get("documentation") is None:
        return None
    try:
        return docs.clean(body["documentation"])
    except HETInputError as exc:
        raise _input_error(exc)


def _file_name(res: HETResult, suffix: str) -> str:
    return f"HET_{res.test_case}_{res.loan.optima_id}_{res.reporting_date.isoformat()}{suffix}"


@router.get("/options")
def het_options():
    return {
        "methods": {k: list(v) for k, v in METHODS.items()},
        "effective_range": list(EFFECTIVE_RANGE),
        "default_irs_workbook": DEFAULT_IRS_WORKBOOK.name,
        "loan_fields": [{"key": f, "kind": k, "label": lbl} for f, k, lbl in LOAN_FIELDS],
        "loan_choices": LOAN_CHOICES,
        "documentation_fields": _json(docs.field_definitions()),
    }


@router.post("/loan-workbook")
async def het_loan_workbook(file: UploadFile = File(...)):
    """A Loan Details workbook's loan fields (the same reader as the command line)."""
    upload = _Upload(file, await file.read(), "loan_details.xlsx")
    try:
        try:
            loan = read_loan_details(upload.path)
        except HETInputError as exc:
            raise _input_error(exc)
        except Exception as exc:  # noqa: BLE001 - any unreadable upload is reported the same
            raise _error(
                422, "workbook", f"{file.filename}: cannot read the Loan Details workbook ({exc})"
            )
        try:
            read_method_rules(upload.path)
            rules = "Method Rules sheet checked against the implemented sequence."
        except HETInputError as exc:
            if any("not found" in i for i in exc.issues):
                rules = "No Method Rules sheet; the implemented sequence is used."
            else:
                raise _input_error(exc)
    finally:
        upload.close()
    return {"file": file.filename, "loan": _json(loan_to_fields(loan)), "method_rules": rules}


@router.post("/documentation-workbook")
async def het_documentation_workbook(file: UploadFile = File(...)):
    """The hedge documentation fields from a workbook's "Hedge Summary" sheet."""
    upload = _Upload(file, await file.read(), "hedge_summary.xlsx")
    try:
        try:
            values = docs.read_documentation_workbook(upload.path)
        except HETInputError as exc:
            raise _input_error(exc)
        except Exception as exc:  # noqa: BLE001
            raise _error(422, "workbook", f"{file.filename}: cannot read the workbook ({exc})")
    finally:
        upload.close()
    return {"file": file.filename, "documentation": docs.to_json(values)}


@router.get("/irs-trade")
def het_irs_trade(optima_id: str = Query(..., min_length=1)):
    """The IRS test case whose Trade ID is ``optima_id`` in the default workbook."""
    try:
        sheet, inputs = find_trade_sheet(DEFAULT_IRS_WORKBOOK, optima_id)
    except HETInputError as exc:
        raise _error(404, "not_found", "; ".join(exc.issues))
    return _json(
        {"workbook": DEFAULT_IRS_WORKBOOK.name, "test_case": sheet, "terms": swap_terms(inputs)}
    )


@router.post("/run")
async def het_run(payload: str = Form(...), irs_workbook: Optional[UploadFile] = File(None)):
    body, res, source = await _run_request(payload, irs_workbook)
    out = result_to_dict(res, source)
    out["documentation_auto"] = docs.auto_values(res)
    out["files"] = {"excel": _file_name(res, ".xlsx"), "pdf": _file_name(res, ".pdf")}
    return out


def _file_response(path: Path, name: str, media: str) -> Response:
    return Response(
        content=path.read_bytes(),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/report")
async def het_report(payload: str = Form(...), irs_workbook: Optional[UploadFile] = File(None)):
    body, res, _ = await _run_request(payload, irs_workbook)
    documentation = _documentation(body)
    name = _file_name(res, ".xlsx")
    tmp = tempfile.mkdtemp(prefix="optima_het_")
    try:
        try:
            path = write_het_workbook(res, Path(tmp) / name, True, documentation)
        except ReportError as exc:
            raise _error(400, "report", str(exc))
        return _file_response(
            path, name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@router.post("/report/pdf")
async def het_report_pdf(payload: str = Form(...), irs_workbook: Optional[UploadFile] = File(None)):
    body, res, _ = await _run_request(payload, irs_workbook)
    documentation = _documentation(body)
    name = _file_name(res, ".pdf")
    tmp = tempfile.mkdtemp(prefix="optima_het_")
    try:
        try:
            path = write_het_pdf(res, documentation, Path(tmp) / name, True)
        except PdfReportError as exc:
            raise _error(400, "report", str(exc))
        return _file_response(path, name, "application/pdf")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
