"""HET engine: loan workbook + IRS test case -> cumulative tests -> HETResult.

Sequence (Method Rules, cumulative): Critical Terms Match; + Dollar Offset (retrospective
and the +/-5% prospective scenarios); + Regression Analysis. Only the steps the selected
method requires are run.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

from market.market_data_layout import MARKET_DATA_ROOT
from services.het import valuation as val
from services.het.contract import METHODS, HETInputError, HETResult, LoanDetails, OffsetResult
from services.het.critical_terms import CTM_RULE, critical_terms_match
from services.het.loan_inputs import read_loan_details, read_method_rules
from services.het.regression import ASSUMPTIONS as REGRESSION_ASSUMPTIONS
from services.het.regression import run_regression

DEFAULT_IRS_WORKBOOK = (
    Path(__file__).resolve().parents[2] / "examples" / "irs" / "Optima_IRS_Test_Case_Inputs_v4.xlsx"
)
SHOCKS = (0.05, -0.05)

DESIGNATION_RULE = (
    "PROVISIONAL: the designation date is the loan's Start date unless given; "
    "fair values at designation are 0 (no designation-date market data is "
    "available to value them)."
)
OFFSET_RULE = (
    "PROVISIONAL: hedge effective ratio = |change in derivative fair value / change "
    "in hypothetical derivative fair value|, on clean values; 80%-125% is shown "
    "as the effectiveness range."
)
EFFECTIVE_RANGE = (0.80, 1.25)


def run_het(
    loan_workbook,
    method: str,
    irs_workbook=DEFAULT_IRS_WORKBOOK,
    designation_date: Optional[date] = None,
    market_root: Path = MARKET_DATA_ROOT,
) -> HETResult:
    """HET for the loan in a Loan Details workbook (its Method Rules sheet is checked)."""
    if method not in METHODS:
        raise HETInputError([f"method {method!r} is not one of {list(METHODS)}"], "method")
    loan_workbook = Path(loan_workbook)
    loan = read_loan_details(loan_workbook)
    notes = []
    try:
        read_method_rules(loan_workbook)
        notes.append("Method Rules sheet read and checked against the implemented sequence.")
    except HETInputError as exc:
        if any("not found" in i for i in exc.issues):
            notes.append("Method Rules sheet not present; the implemented sequence is used.")
        else:
            raise
    return run_het_for_loan(loan, method, irs_workbook, designation_date, market_root, notes)


def run_het_for_loan(
    loan: LoanDetails,
    method: str,
    irs_workbook=DEFAULT_IRS_WORKBOOK,
    designation_date: Optional[date] = None,
    market_root: Path = MARKET_DATA_ROOT,
    notes: Optional[list] = None,
) -> HETResult:
    """HET for loan terms already read (workbook or screen); same steps as ``run_het``."""
    if method not in METHODS:
        raise HETInputError([f"method {method!r} is not one of {list(METHODS)}"], "method")
    notes = list(notes or [])
    steps = list(METHODS[method])

    sheet, actual_inputs = val.find_trade_sheet(irs_workbook, loan.optima_id)
    reporting = actual_inputs["trade"]["valuation_date"]
    designation = designation_date or loan.start_date
    if designation is None:
        raise HETInputError(
            ["designation date: not given and the loan's Start date is empty"], "designation date"
        )
    if designation > reporting:
        raise HETInputError(
            [f"designation date {designation} is after the reporting date {reporting}"],
            "designation date",
        )
    notes.append(
        f"Actual derivative: {Path(irs_workbook).name} [{sheet}], Trade ID {loan.optima_id}."
    )

    result = HETResult(
        loan=loan,
        method=method,
        steps_run=[],
        designation_date=designation,
        reporting_date=reporting,
        notes=notes,
        test_case=sheet,
    )

    # 1. Critical Terms Match
    result.critical_terms = critical_terms_match(loan, actual_inputs)
    result.steps_run.append("Critical Terms Match")
    notes.append(CTM_RULE)
    notes.append(
        "Critical Terms Match: "
        + ("PASSED" if result.critical_terms.passed else "FAILED (see the mismatches)")
    )

    # valuations (needed by the reports in every method)
    hypo_inputs = val.hypothetical_inputs(actual_inputs, loan)
    actual_priced = val.price_inputs(actual_inputs, f"{sheet} (actual)", market_root)
    hypo_priced = val.price_inputs(hypo_inputs, f"{sheet} (hypothetical)", market_root)
    result.actual = val.summarise("Actual", actual_inputs, actual_priced)
    result.hypothetical = val.summarise("Hypothetical", hypo_inputs, hypo_priced)
    notes.append(val.HYPO_RULE)
    notes.append(val.ACCRUED_RULE)
    for note in actual_priced.notes + hypo_priced.notes:
        if note not in notes:
            notes.append(note)

    # 2. Dollar Offset: retrospective and prospective
    if "Dollar Offset" in steps:
        result.designation_values = {"actual": 0.0, "hypothetical": 0.0}
        notes.append(DESIGNATION_RULE)
        result.retrospective = OffsetResult(
            "Retrospective", 0.0, result.actual.clean, 0.0, result.hypothetical.clean
        )
        for shock in SHOCKS:
            key = f"{shock:+.0%}"
            sa = val.summarise("Actual", actual_inputs, actual_priced, shock)
            sh = val.summarise("Hypothetical", hypo_inputs, hypo_priced, shock)
            result.shocked[f"actual{key}"] = sa
            result.shocked[f"hypothetical{key}"] = sh
            result.prospective[key] = OffsetResult(
                f"Prospective {key}",
                result.actual.clean,
                sa.clean,
                result.hypothetical.clean,
                sh.clean,
            )
        notes.append(val.SHOCK_RULE)
        notes.append(OFFSET_RULE)
        for name, offset in [("Retrospective", result.retrospective)] + [
            (f"Prospective {k}", o) for k, o in result.prospective.items()
        ]:
            ratio = offset.ratio
            verdict = (
                "not computable (no change in the hypothetical derivative)"
                if ratio is None
                else f"{ratio:.2%} - "
                + ("within" if EFFECTIVE_RANGE[0] <= ratio <= EFFECTIVE_RANGE[1] else "OUTSIDE")
                + " 80%-125%"
            )
            notes.append(f"{name} hedge effective ratio: {verdict}")
        result.steps_run.append("Dollar Offset")

    # 3. Regression Analysis
    if "Regression Analysis" in steps:
        result.regression = run_regression(result.actual, result.hypothetical)
        result.regression_status = result.regression.status
        notes.extend(f"PROVISIONAL: {a}" for a in REGRESSION_ASSUMPTIONS)
        notes.append("Regression Analysis: " + result.regression_status)
        result.steps_run.append("Regression Analysis")
    return result
