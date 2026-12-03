"""Hedge documentation: the "Hedge Designation and Assessment Summary" (items 1-18).

The layout and wording follow the SME's template script (sheet "Hedge Summary": Sl No.,
Particulars, sub-particular, Description). Two kinds of fields:

* **user** fields: client name, narratives, pick-lists, sign-off. Their defaults are the
  template's own wording; the template's placeholders ("dd-mm-yyyy", "XXX", "Pay/Receive",
  ...) are never printed as values.
* **auto** fields: loan and swap terms, dates and the methods run. They are always taken
  from the HET result, so the documentation cannot disagree with the test.

``report_rows`` gives the numbered rows used by both the Excel "Hedge Summary" sheet and
the PDF report; ``read_documentation_workbook`` reads a saved "Hedge Summary" sheet back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from services.het.contract import HETInputError, HETResult

SHEET = "Hedge Summary"
TITLE = "Hedge Designation and Assessment Summary"
FREQUENCIES = ["Monthly", "Quarterly", "Half-yearly", "Annually"]
METHOD_LABELS = {
    "Critical Terms Match": "Critical Term Matching (CTM)",
    "Dollar Offset": "Dollar Offset (DO)",
    "Regression Analysis": "Regression Analysis (RA)",
}


@dataclass(frozen=True)
class DocField:
    key: str
    no: int  # Sl No. of the template
    particular: str  # column B
    label: Optional[str]  # column C (sub-particular); None for a one-row item
    kind: str  # text | textarea | select | date | auto
    default: Any = None
    options: Tuple[str, ...] = ()


_VALIDITY = (
    "Any change in the critical terms of the hedge item and Hedge instrument over the life "
    "of hedge will lead to discontinuation of the hedging relationship."
)
_HI = "Hedged Item (Underlying Exposure / Hypothetical Derivative)"
_HIN = "Hedging Instrument"
_EA = "Effectiveness Assessment"
_EM = "Effectiveness Measurement"
_ER = "Effectiveness Requirements"

FIELDS: Tuple[DocField, ...] = (
    DocField("optima_id", 1, "Optima ID", None, "auto"),
    DocField("client_name", 2, "Client name", None, "text", ""),
    DocField("testing_identifier", 3, "Effectiveness testing identifier", None, "text", ""),
    DocField(
        "risk_objective",
        4,
        "Risk management objective",
        None,
        "textarea",
        "This relationship is in accordance with our Risk Management Policy as approved in the "
        "BoD Meeting held on _______. The objective of the hedge is to mitigate the "
        "variability of the cash flows stemming from the floating rate coupon payments.",
    ),
    DocField(
        "nature_of_risk",
        5,
        "Nature of the risk",
        None,
        "text",
        "Interest Rate Risk on the total notional",
    ),
    DocField(
        "risk_strategy",
        6,
        "Risk Management Strategy for undertaking the hedge",
        None,
        "textarea",
        "This hedging objective is consistent with the entity's overall interest rate risk "
        "management strategy of converting the floating rate liability into the fixed rate "
        "liability of the Loan.",
    ),
    DocField(
        "hedge_type",
        7,
        "Type of the hedge",
        None,
        "select",
        "Cash flow hedge - for the interest portion of the Loan",
        ("Cash flow hedge - for the interest portion of the Loan", "Fair value hedge"),
    ),
    DocField("designation_date", 8, "Date of designation of hedging relationship", None, "auto"),
    DocField(
        "exposure_element",
        9,
        "Exposure element to be tested",
        None,
        "select",
        "Spot",
        ("Spot", "Forward"),
    ),
    # 10 hedged item
    DocField(
        "hi_description",
        10,
        _HI,
        "Description of Hedged Item",
        "text",
        "The cash flows stemming from the Interest of the Loan",
    ),
    DocField(
        "hi_exposure",
        10,
        _HI,
        "Identified exposure from underlying",
        "select",
        "Complete underlying is hedged",
        ("Complete underlying is hedged", "Partial underlying is hedged"),
    ),
    DocField("hi_partial_description", 10, _HI, "Partial hedge description", "text", ""),
    DocField("hi_trade_date", 10, _HI, "Transaction / Trade Date", "auto"),
    DocField("hi_effective_date", 10, _HI, "Effective / Start Date", "auto"),
    DocField("hi_maturity_date", 10, _HI, "Maturity Date", "auto"),
    DocField(
        "hi_position",
        10,
        _HI,
        "Hedged Item Position (Cashflow to be paid or received)",
        "select",
        "Pay",
        ("Pay", "Receive"),
    ),
    DocField("hi_currency", 10, _HI, "Currency", "auto"),
    DocField("hi_notional", 10, _HI, "Notional", "auto"),
    DocField("hi_floating_rate", 10, _HI, "Floating Rate", "auto"),
    DocField("hi_spread", 10, _HI, "Spread", "auto"),
    DocField("hi_frequency", 10, _HI, "Frequency", "auto"),
    # 11 hedging instrument
    DocField(
        "hin_description",
        11,
        _HIN,
        "Description of Hedging Instrument",
        "textarea",
        "The cash flows stemming from the Interest rate is hedged by way of converting the "
        "floating rate liability into fixed rate. The hedging instrument is interest rate swap "
        "as detailed below",
    ),
    DocField("hin_derivative", 11, _HIN, "Derivative", "auto"),
    DocField("hin_deal_reference", 11, _HIN, "Deal Reference No", "text", ""),
    DocField("hin_counterparty", 11, _HIN, "Contractual Party Bank", "text", ""),
    DocField("hin_direction", 11, _HIN, "Direction", "auto"),
    DocField("hin_trade_date", 11, _HIN, "Transaction / Trade Date", "date", None),
    DocField("hin_effective_date", 11, _HIN, "Effective / Start Date", "auto"),
    DocField("hin_maturity_date", 11, _HIN, "Maturity Date", "auto"),
    DocField(
        "hin_market", 11, _HIN, "Type of hedge", "select", "On market", ("On market", "Off-market")
    ),
    DocField("hin_currency", 11, _HIN, "Currency", "auto"),
    DocField("hin_notional", 11, _HIN, "Notional", "auto"),
    DocField("hin_floating_rate", 11, _HIN, "Floating Rate (Rec)", "auto"),
    DocField("hin_spread", 11, _HIN, "Spread", "auto"),
    DocField("hin_fixed_rate", 11, _HIN, "Fixed Rate (Pay)", "auto"),
    DocField("hin_frequency", 11, _HIN, "Frequency", "auto"),
    # 12 effectiveness assessment (retrospective)
    DocField("retro_type", 12, _EA, "Type of test", "auto"),
    DocField("retro_method", 12, _EA, "Method of Testing", "auto"),
    DocField(
        "retro_basis",
        12,
        _EA,
        "Basis of testing",
        "select",
        "Cumulative",
        ("Cumulative", "Periodic"),
    ),
    DocField(
        "retro_frequency",
        12,
        _EA,
        "Frequency of hedge effectiveness test",
        "select",
        "Quarterly",
        tuple(FREQUENCIES),
    ),
    DocField("validity", 12, _EA, "Validity", "textarea", _VALIDITY),
    # 13 effectiveness measurement (prospective)
    DocField("pro_type", 13, _EM, "Type of test", "auto"),
    DocField("pro_method", 13, _EM, "Method of Testing", "auto"),
    DocField(
        "pro_frequency",
        13,
        _EM,
        "Frequency of hedge effectiveness test",
        "select",
        "Quarterly",
        tuple(FREQUENCIES),
    ),
    DocField("pro_validity", 13, _EM, "Validity", "auto"),  # same text as item 12
    # 14 effectiveness requirements
    DocField(
        "economic_relationship",
        14,
        _ER,
        "Economic Relationship",
        "textarea",
        "As the critical terms of the hedged item and hedging instrument (notional, interest "
        "periods, underlying and fixed rates) are matching and the interest cashflows are "
        "off-setting, hence economic relationship exists.\n\nThis also confirms that the "
        "hedging instrument and hedged item have values that generally move in the opposite "
        "direction because of the same hedged risk.",
    ),
    DocField(
        "credit_risk",
        14,
        _ER,
        "Credit risk",
        "text",
        "Credit risk is calculated separately and accounted for",
    ),
    DocField(
        "ineffectiveness_sources",
        14,
        _ER,
        "Analysis of expected sources of hedge ineffectiveness",
        "textarea",
        "1: Timing difference\n2: Basis risk\n3: Any other change in the critical terms of the "
        "hedge item and hedging instrument",
    ),
    # 15-18 sign-off
    DocField("prepared_by", 15, "Hedge Documentation Prepared by:", None, "text", ""),
    DocField("reviewed_by", 16, "Hedge Documentation Reviewed by:", None, "text", ""),
    DocField("doc_date", 17, "Date:", None, "date", None),
    DocField("signature", 18, "Signature:", None, "auto"),
)
BY_KEY = {f.key: f for f in FIELDS}
USER_KEYS = tuple(f.key for f in FIELDS if f.kind != "auto")

# the template's placeholders: never values
_PLACEHOLDERS = {
    "dd-mm-yyyy",
    "spot/forward",
    "complete underlying is hedged / partial underlying is hedged",
    "description format",
    "pay/receive",
    "xxx",
    "xxxxxxx",
    "mibor/sofr",
    "bps",
    "m/q/sa/a",
    "xx",
    "on market / off-market",
    "cumulative / periodic",
    "monthly/quarterly etc., customize",
    "irs",
    "critical term matching (ctm)/dollar offset (do)/regression analysis (ra)",
    "xyz123",
    "abc",
    "123xyz",
    "abcd1234",
    "xyz",
}


def defaults() -> Dict[str, Any]:
    """The user fields with the template's default wording."""
    return {f.key: f.default for f in FIELDS if f.kind != "auto"}


def field_definitions() -> List[Dict[str, Any]]:
    """For the screen: every field with its number, labels, kind, options and default."""
    return [
        {
            "key": f.key,
            "no": f.no,
            "particular": f.particular,
            "label": f.label,
            "kind": f.kind,
            "default": f.default,
            "options": list(f.options),
        }
        for f in FIELDS
    ]


def _d(value: Optional[date]) -> str:
    return value.strftime("%d-%m-%Y") if value else ""


def _amount(value: Optional[float]) -> str:
    return "" if value is None else f"{value:,.2f}".rstrip("0").rstrip(".")


def _freq(text: Any) -> str:
    key = str(text or "").lower().replace("-", "").replace(" ", "")
    return {"monthly": "M", "quarterly": "Q", "semiannual": "SA", "annual": "A"}.get(
        key, str(text or "")
    )


def _index(ccy: str, benchmark: str) -> str:
    b = str(benchmark or "")
    return b if b.upper().startswith(str(ccy).upper()) else f"{ccy} {b}".strip()


def auto_values(res: HETResult) -> Dict[str, str]:
    """The auto fields, from the HET result."""
    loan, a = res.loan, res.actual
    ti = a.trade_inputs
    trade, fx, fl = ti["trade"], ti["fixed_leg"], ti["floating_leg"]
    ccy = trade["currency"]
    sched = (ti.get("notional") or {}).get("schedule") or []
    swap_notional = float(sched[0]["notional"]) if sched else float(trade["notional"])
    fixed_pays = fx["direction"] == "Pay"
    methods = ", ".join(METHOD_LABELS[s] for s in res.steps_run)
    spread_bp = fl.get("spread_bp") or 0
    return {
        "optima_id": loan.optima_id or "",
        "designation_date": _d(res.designation_date),
        "hi_trade_date": _d(loan.start_date),
        "hi_effective_date": _d(loan.effective_date),
        "hi_maturity_date": _d(loan.maturity_date),
        "hi_currency": loan.currency or "",
        "hi_notional": _amount(loan.hedged_amount),
        "hi_floating_rate": loan.coupon_benchmark or "",
        "hi_spread": "" if loan.spread_bp is None else f"{loan.spread_bp:g} bps",
        "hi_frequency": _freq(loan.repayment_frequency),
        "hin_derivative": "IRS",
        "hin_direction": "Pay fixed / Receive floating"
        if fixed_pays
        else "Receive fixed / Pay floating",
        "hin_effective_date": _d(trade["effective_date"]),
        "hin_maturity_date": _d(trade["maturity_date"]),
        "hin_currency": ccy,
        "hin_notional": _amount(swap_notional),
        "hin_floating_rate": (
            f"{_index(ccy, fl['benchmark'])} {fl.get('index_tenor') or ''}".strip()
        ),
        "hin_spread": f"{spread_bp:g} bps",
        "hin_fixed_rate": f"{float(fx['rate_percent']):.4g}%",
        "hin_frequency": _freq(fx["payment_frequency"]),
        "retro_type": "Retrospective Testing (not applicable at the inception date)",
        "retro_method": methods,
        "pro_type": "Prospective Testing",
        "pro_method": methods,
        "signature": "",
    }


def _parse_doc_date(value: Any, where: str, issues: List[str]) -> Optional[date]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if text.lower() in _PLACEHOLDERS:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    issues.append(f"{where}: {text!r} is not a date")
    return None


def clean(values: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """User values checked and completed: unknown keys and bad dates/options are errors;
    missing keys take the default; auto keys sent are ignored (the result decides them)."""
    values = dict(values or {})
    issues = []
    unknown = sorted(k for k in values if k not in BY_KEY)
    if unknown:
        issues.append(f"unknown documentation fields: {unknown}")
    out = defaults()
    for key in USER_KEYS:
        if key not in values:
            continue
        f, value = BY_KEY[key], values[key]
        if f.kind == "date":
            out[key] = _parse_doc_date(value, f"documentation {key}", issues)
        elif value is None:
            out[key] = "" if f.kind != "select" else f.default
        else:
            text = str(value).strip()
            if f.kind == "select" and text not in f.options:
                issues.append(f"documentation {key}: {text!r} is not one of {list(f.options)}")
            out[key] = text
    if issues:
        raise HETInputError(issues, "hedge documentation")
    return out


def report_rows(doc: Dict[str, Any], res: HETResult) -> List[Tuple[int, str, List[Tuple]]]:
    """[(Sl No., Particulars, [(sub-particular or None, description), ...])] in order."""
    doc = clean(doc)
    auto = auto_values(res)
    auto["pro_validity"] = doc.get("validity") or ""
    groups: List[Tuple[int, str, List[Tuple]]] = []
    for f in FIELDS:
        if f.kind == "auto":
            text = auto.get(f.key, "")
        elif f.kind == "date":
            text = _d(doc.get(f.key))
        else:
            text = doc.get(f.key) or ""
        if f.key == "hi_partial_description" and doc.get("hi_exposure", "").startswith("Complete"):
            text = text or "Not applicable"
        if groups and groups[-1][0] == f.no:
            groups[-1][2].append((f.label, text))
        else:
            groups.append((f.no, f.particular, [(f.label, text)]))
    return groups


# ── Excel: write and read the "Hedge Summary" sheet ─────────────────────────────
def write_documentation_sheet(wb, doc: Dict[str, Any], res: HETResult, index=None):
    """Add the "Hedge Summary" sheet, in the template's layout, to an openpyxl workbook."""
    from openpyxl.styles import Alignment, Border, Font, Side

    ws = wb.create_sheet(SHEET, index)
    thin = Side(border_style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="top", wrap_text=True)
    for col, width in zip("ABCD", (10, 40, 35, 80)):
        ws.column_dimensions[col].width = width
    ws.merge_cells("A1:D1")
    ws["A1"] = TITLE
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = center
    for col, text in enumerate(["Sl No.", "Particulars", "", "Description"], start=1):
        cell = ws.cell(2, col, text)
        cell.font, cell.alignment, cell.border = Font(bold=True), center, border
    row = 3
    for no, particular, items in report_rows(doc, res):
        start = row
        for i, (label, text) in enumerate(items):
            if i == 0:
                ws.cell(row, 1, no)
                ws.cell(row, 2, particular)
            ws.cell(row, 3, label)
            ws.cell(row, 4, text)
            for col in range(1, 5):
                ws.cell(row, col).border = border
                ws.cell(row, col).alignment = left
            row += 1
        if len(items) > 1:
            ws.merge_cells(start_row=start, start_column=1, end_row=row - 1, end_column=1)
            ws.merge_cells(start_row=start, start_column=2, end_row=row - 1, end_column=2)
    return ws


def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def read_documentation_workbook(path) -> Dict[str, Any]:
    """User fields from a "Hedge Summary" sheet (template layout). Auto fields and the
    template's placeholders are skipped; labels not recognised are errors."""
    from openpyxl import load_workbook

    path = Path(path)
    wb = load_workbook(path, data_only=True)
    try:
        if SHEET not in wb.sheetnames:
            raise HETInputError([f"sheet {SHEET!r} not found (sheets: {wb.sheetnames})"], path.name)
        rows = list(wb[SHEET].iter_rows(min_row=3, max_col=4, values_only=True))
    finally:
        wb.close()
    lookup = {(f.no, _norm(f.label or f.particular)): f for f in FIELDS}
    values: Dict[str, Any] = {}
    issues: List[str] = []
    no = None
    for i, (a, b, c, d) in enumerate(rows, start=3):
        if a not in (None, ""):
            try:
                no = int(a)
            except (TypeError, ValueError):
                issues.append(f"{SHEET}!A{i}: {a!r} is not an item number")
                continue
        if no is None or (b is None and c is None and d is None):
            continue
        label = c if c not in (None, "") else b
        f = lookup.get((no, _norm(label)))
        if f is None:
            issues.append(f"{SHEET} row {i}: item {no} {label!r} is not in the template")
            continue
        if f.kind == "auto":
            continue
        if f.kind == "date":
            values[f.key] = _parse_doc_date(d, f"{SHEET}!D{i}", issues)
            continue
        text = "" if d is None else str(d).strip()
        if text.lower() in _PLACEHOLDERS:
            continue
        if f.key == "hi_partial_description" and text == "Not applicable":
            continue  # written by report_rows for a complete hedge
        if f.kind == "select":
            match = next((o for o in f.options if _norm(o) == _norm(text)), None)
            if match is None:
                match = next((o for o in f.options if _norm(text) in _norm(o)), None)
            if match is None:
                issues.append(f"{SHEET}!D{i}: {text!r} is not one of {list(f.options)}")
                continue
            text = match
        values[f.key] = text
    if issues:
        raise HETInputError(issues, path.name)
    return clean(values)


def to_json(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in doc.items()}
