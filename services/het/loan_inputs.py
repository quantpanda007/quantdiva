"""Read the Loan Details workbook: the "Loan Details" and "Method Rules" sheets.

Loan Details: labels in column A, values in column B, found by label (not by cell
address). Empty cells and the text "None" are None; nothing is defaulted. Spread: a
percentage-formatted cell (or text such as "0.30%") is converted to basis points; a plain
number is read as basis points.

Method Rules: a table with a "User selection" column and a "Backend operations" column.
It must state exactly the cumulative sequence the engine implements
(``contract.METHODS``); a different rule is an error, never silently reinterpreted.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from services.het.contract import METHODS, HETInputError, LoanDetails

LOAN_SHEET = "Loan Details"
RULES_SHEET = "Method Rules"

# label (lower case, spaces collapsed) -> (field, kind); "Repaymant" is the template's spelling
_LABELS: Dict[str, Tuple[str, str]] = {
    "optima id": ("optima_id", "text"),
    "transaction id": ("transaction_id", "text"),
    "currency": ("currency", "text"),
    "notional": ("notional", "number"),
    "drawdown rate": ("drawdown_rate", "number"),
    "start date": ("start_date", "date"),
    "effective date": ("effective_date", "date"),
    "maturity date": ("maturity_date", "date"),
    "coupon benchmark": ("coupon_benchmark", "text"),
    "spread": ("spread_bp", "spread"),
    "repayment frequency": ("repayment_frequency", "text"),
    "repaymant frequency": ("repayment_frequency", "text"),
    "drawdown frequency": ("drawdown_frequency", "text"),
    "day count convention": ("day_count", "text"),
    "arrear/advance": ("arrear_advance", "text"),
    "stub start date": ("stub_start_date", "date"),
    "stub end date": ("stub_end_date", "date"),
}
_REQUIRED = (
    "optima_id",
    "currency",
    "notional",
    "drawdown_rate",
    "effective_date",
    "maturity_date",
    "coupon_benchmark",
    "repayment_frequency",
)


def _key(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in ("", "none", "-"))


def _parse_date(value: Any, where: str, issues: List[str]) -> Optional[date]:
    if _empty(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%b-%y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    issues.append(f"{where}: {text!r} is not a date")
    return None


def _parse_number(value: Any, where: str, issues: List[str]) -> Optional[float]:
    if _empty(value):
        return None
    if isinstance(value, bool):
        issues.append(f"{where}: {value!r} is not a number")
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        issues.append(f"{where}: {value!r} is not a number")
        return None


def _parse_spread(cell, where: str, issues: List[str]) -> Optional[float]:
    value = cell.value
    if _empty(value):
        return None
    if isinstance(value, str) and value.strip().endswith("%"):
        number = _parse_number(value.strip()[:-1], where, issues)
        return None if number is None else number * 100.0  # 0.30% -> 30 bp
    number = _parse_number(value, where, issues)
    if number is None:
        return None
    if "%" in (cell.number_format or ""):
        return number * 10000.0  # 0.003 shown as 0.30%
    return number  # plain number: bp


def read_loan_details(path) -> LoanDetails:
    from openpyxl import load_workbook

    path = Path(path)
    wb = load_workbook(path, data_only=True)
    try:
        if LOAN_SHEET not in wb.sheetnames:
            raise HETInputError(
                [f"sheet {LOAN_SHEET!r} not found (sheets: {wb.sheetnames})"], path.name
            )
        ws = wb[LOAN_SHEET]
        issues: List[str] = []
        values: Dict[str, Any] = {}
        for row in ws.iter_rows(min_col=1, max_col=3):
            label = _key(row[0].value)
            if label not in _LABELS:
                continue
            name, kind = _LABELS[label]
            cell = row[1]
            if _empty(cell.value) and len(row) > 2 and not _empty(row[2].value):
                cell = row[2]  # value placed one column further right
            where = f"{LOAN_SHEET}!{cell.coordinate} ({row[0].value})"
            if name in values:
                issues.append(f"{where}: label appears more than once")
                continue
            if kind == "date":
                values[name] = _parse_date(cell.value, where, issues)
            elif kind == "number":
                values[name] = _parse_number(cell.value, where, issues)
            elif kind == "spread":
                values[name] = _parse_spread(cell, where, issues)
            else:
                values[name] = None if _empty(cell.value) else str(cell.value).strip()
        fields = {f for f, _ in _LABELS.values()}
        missing_labels = sorted(fields - set(values))
        if missing_labels:
            issues.append(f"labels not found in column A: {missing_labels}")
        for name in _REQUIRED:
            if name in values and values[name] is None:
                issues.append(f"{name}: required, but empty")
        if issues:
            raise HETInputError(issues, path.name)
        return LoanDetails(source=path.name, **{f: values.get(f) for f in fields})
    finally:
        wb.close()


def _split_operations(text: str) -> Tuple[str, ...]:
    parts = re.split(r"\s*(?:→|->|,|;|\bfollowed by\b|\bthen\b)\s*", str(text or ""))
    return tuple(p.strip() for p in parts if p and p.strip())


def read_method_rules(path) -> Dict[str, Tuple[str, ...]]:
    """The Method Rules table, checked against the implemented sequence."""
    from openpyxl import load_workbook

    path = Path(path)
    wb = load_workbook(path, data_only=True)
    try:
        if RULES_SHEET not in wb.sheetnames:
            raise HETInputError([f"sheet {RULES_SHEET!r} not found"], path.name)
        ws = wb[RULES_SHEET]
        rows = [[c for c in r] for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    header = None
    for i, r in enumerate(rows):
        keys = [_key(c) for c in r]
        if "user selection" in keys and any(k.startswith("backend operation") for k in keys):
            header = (
                i,
                keys.index("user selection"),
                next(j for j, k in enumerate(keys) if k.startswith("backend operation")),
            )
            break
    if header is None:
        raise HETInputError(
            ["Method Rules: header 'User selection' / 'Backend operations' not found"], path.name
        )
    start, sel_col, ops_col = header
    rules: Dict[str, Tuple[str, ...]] = {}
    for r in rows[start + 1 :]:
        if sel_col >= len(r) or _empty(r[sel_col]):
            continue
        rules[str(r[sel_col]).strip()] = _split_operations(r[ops_col] if ops_col < len(r) else "")
    issues = []
    if set(rules) != set(METHODS):
        issues.append(
            f"Method Rules selections {sorted(rules)} differ from the implemented "
            f"methods {sorted(METHODS)}"
        )
    for name, ops in rules.items():
        if name in METHODS and tuple(o.lower() for o in ops) != tuple(
            o.lower() for o in METHODS[name]
        ):
            issues.append(
                f"Method Rules: {name!r} -> {list(ops)} differs from the implemented "
                f"sequence {list(METHODS[name])}"
            )
    if issues:
        raise HETInputError(issues, path.name)
    return rules


# ── loan terms entered on screen ────────────────────────────────────────────────
LOAN_FIELDS: Tuple[Tuple[str, str, str], ...] = tuple(
    (field, kind, label)
    for label, (field, kind) in _LABELS.items()
    if label != "repaymant frequency"
)


def loan_from_fields(values: Dict[str, Any], source: str = "screen") -> LoanDetails:
    """LoanDetails from field values (as the screen sends them), checked like the workbook.

    Keys are the LoanDetails field names. Dates: ISO text (or date). Numbers: numbers or
    numeric text. ``spread_bp``: basis points. Empty text / None are None; nothing defaulted.
    """
    issues: List[str] = []
    parsed: Dict[str, Any] = {}
    known = {f for f, _, _ in LOAN_FIELDS}
    unknown = sorted(set(values) - known)
    if unknown:
        issues.append(f"unknown loan fields: {unknown}")
    for field, kind, _label in LOAN_FIELDS:
        value = values.get(field)
        where = f"loan {field}"
        if kind == "date":
            parsed[field] = _parse_date(value, where, issues)
        elif kind in ("number", "spread"):
            parsed[field] = _parse_number(value, where, issues)
        else:
            parsed[field] = None if _empty(value) else str(value).strip()
    for name in _REQUIRED:
        if parsed.get(name) is None and not any(i.startswith(f"loan {name}:") for i in issues):
            issues.append(f"{name}: required, but empty")
    if issues:
        raise HETInputError(issues, source)
    return LoanDetails(source=source, **parsed)


def loan_to_fields(loan: LoanDetails) -> Dict[str, Any]:
    """The inverse of ``loan_from_fields`` (dates as ISO text) for filling the screen."""
    out: Dict[str, Any] = {}
    for field, _kind, _label in LOAN_FIELDS:
        value = getattr(loan, field)
        out[field] = value.isoformat() if isinstance(value, date) else value
    return out
