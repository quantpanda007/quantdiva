"""Swap valuations for HET, all through the existing IRS engine.

* The actual derivative is the IRS test case whose Trade ID equals the loan's Optima ID,
  read from the IRS input workbook with the existing reader and priced with
  ``normalize`` -> ``price_normalized`` (``price_irs_engine``). No pricing is done here.
* The hypothetical derivative is priced the same way, built from the loan terms on the
  actual swap's conventions (PROVISIONAL rule, see ``HYPO_RULE``).
* Accrued interest and clean values, and the prospective shock, are arithmetic on the
  engine's own cashflow rows (PROVISIONAL rules evidenced by the reference reports).
"""

from __future__ import annotations

import copy
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import QuantLib as ql

from market.market_data_layout import MARKET_DATA_ROOT
from services.het.contract import HETInputError, LoanDetails, SwapValuation
from services.irs_inputs.excel_reader import WorkbookReadError, read_trade_sheet
from services.irs_inputs.normalizer import normalize
from services.irs_inputs.pricing import PricedTrade, price_normalized

ACCRUED_RULE = (
    "PROVISIONAL (reference reports): accrued = notional x period rate x day "
    "count fraction from accrual start to the reporting date, in the leg's day "
    "count; the floating leg uses the period's projected rate. Clean = NPV - net "
    "accrued."
)
SHOCK_RULE = (
    "PROVISIONAL (reference reports): a shock of s scales each projected floating "
    "index rate by (1 + s); spread, fixed leg and discount factors are unchanged; "
    "floating accrued scales the same way; as in the reference, this includes the "
    "current period even when its rate is already fixed."
)
HYPO_RULE = (
    "PROVISIONAL (SME sample layout, confirmed for the demo): the hypothetical derivative "
    "is built from the loan terms - notional = the loan's hedged amount (the swap's "
    "amortisation profile scaled to it), effective and maturity dates and payment "
    "frequency from the loan, day count from the loan; legs opposite to the actual swap; "
    "fixed rate = the actual swap's fixed rate; floating spread NIL. Schedule conventions "
    "(calendar, business day, fixing, compounding) are the actual swap's. Where the swap "
    "has an amortisation schedule and the loan's dates or frequency differ from it, the "
    "loan's own amortisation schedule is needed and the run stops with that message."
)


def find_trade_sheet(irs_workbook, optima_id: str) -> Tuple[str, Dict[str, Any]]:
    """The worksheet of the IRS input workbook whose Trade ID is ``optima_id``."""
    from openpyxl import load_workbook

    irs_workbook = Path(irs_workbook)
    wb = load_workbook(irs_workbook, read_only=True)
    try:
        sheets = list(wb.sheetnames)
    finally:
        wb.close()
    found = []
    problems = []
    for sheet in sheets:
        try:
            inputs = read_trade_sheet(irs_workbook, sheet)
        except WorkbookReadError as exc:
            problems.append(f"{sheet}: {exc}")
            continue
        if str(inputs["trade"].get("trade_id") or "").strip() == optima_id.strip():
            found.append((sheet, inputs))
    if not found:
        raise HETInputError(
            [
                f"no IRS trade with Trade ID {optima_id!r} in {irs_workbook.name} "
                f"(sheets read: {len(sheets) - len(problems)} of {len(sheets)})"
            ],
            "Optima ID lookup",
        )
    if len(found) > 1:
        raise HETInputError(
            [f"Trade ID {optima_id!r} appears on several sheets: {[s for s, _ in found]}"],
            "Optima ID lookup",
        )
    return found[0]


def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9/]", "", str(text or "").lower())


def hypothetical_inputs(actual: Dict[str, Any], loan: LoanDetails) -> Dict[str, Any]:
    """The hypothetical derivative's trade inputs, from the loan terms (see HYPO_RULE)."""
    hypo = copy.deepcopy(actual)
    issues = []
    flip = {"Pay": "Receive", "Receive": "Pay"}
    for leg in ("fixed_leg", "floating_leg"):
        direction = hypo[leg]["direction"]
        if direction not in flip:
            issues.append(f"{leg}.direction {direction!r} is not Pay/Receive")
        else:
            hypo[leg]["direction"] = flip[direction]
    hypo["floating_leg"]["spread_bp"] = 0

    trade = hypo["trade"]
    schedule = (hypo.get("notional") or {}).get("schedule") or []
    initial = float(schedule[0]["notional"]) if schedule else float(trade["notional"])
    hedged = loan.hedged_amount
    if hedged is None or hedged <= 0:
        issues.append(f"loan hedged amount {hedged!r} is not a positive amount")
    elif initial <= 0:
        issues.append(f"swap initial notional {initial!r} is not positive")
    else:
        scale = hedged / initial
        trade["notional"] = float(trade["notional"]) * scale
        for row in schedule:
            row["notional"] = float(row["notional"]) * scale
            if row.get("amortisation_amount") is not None:
                row["amortisation_amount"] = float(row["amortisation_amount"]) * scale

    differs = []
    for name, loan_value in (
        ("effective_date", loan.effective_date),
        ("maturity_date", loan.maturity_date),
    ):
        if loan_value is not None and loan_value != trade[name]:
            differs.append(f"{name}: loan {loan_value}, swap {trade[name]}")
            trade[name] = loan_value
    if loan.repayment_frequency:
        for leg in ("fixed_leg", "floating_leg"):
            swap_freq = hypo[leg].get("payment_frequency")
            if _norm(swap_freq) != _norm(loan.repayment_frequency):
                differs.append(
                    f"{leg} payment frequency: loan {loan.repayment_frequency!r}, "
                    f"swap {swap_freq!r}"
                )
                hypo[leg]["payment_frequency"] = loan.repayment_frequency
    if differs and schedule:
        issues.append(
            "the loan's dates/frequency differ from the swap's amortisation schedule ("
            + "; ".join(differs)
            + "); the hypothetical cannot be built on the loan's terms without the loan's "
            "own amortisation schedule (open SME item)"
        )
    if loan.day_count:
        for leg in ("fixed_leg", "floating_leg"):
            hypo[leg]["day_count"] = loan.day_count
    if issues:
        raise HETInputError(issues, "hypothetical derivative")
    trade["trade_id"] = f"{actual['trade']['trade_id']}-HYPO"
    return hypo


def shocked_rate(rate: Optional[float], spread: Optional[float], shock: float) -> Optional[float]:
    """Floating-leg period rate after scaling the projected index rate by (1 + shock)."""
    if rate is None or not shock:
        return rate
    spread = spread or 0.0
    return (rate - spread) * (1.0 + shock) + spread


def price_inputs(
    trade_inputs: Dict[str, Any], source: str, market_root: Path = MARKET_DATA_ROOT
) -> PricedTrade:
    return price_normalized(normalize(trade_inputs, source=source), market_root)


def _day_counter(convention) -> ql.DayCounter:
    # the engine's own mapping (instruments/rates/irs/fixed_leg.py)
    from instruments.rates.irs.fixed_leg import _day_counter as engine_day_counter

    return engine_day_counter(convention)


def _ql(d: date) -> ql.Date:
    return ql.Date(d.day, d.month, d.year)


def _shocked_rate(row, shock: float) -> float:
    if row.leg != "floating":
        return row.rate
    return shocked_rate(row.rate, row.spread, shock)


def summarise(
    label: str, trade_inputs: Dict[str, Any], priced: PricedTrade, shock: float = 0.0
) -> SwapValuation:
    """Leg PVs, NPV and accrued from the engine rows; ``shock`` per SHOCK_RULE."""
    trade = priced.engine_outputs[0].trade
    valuation = priced.valuation_date
    day_count = {"fixed": trade.fixed_terms.day_count, "floating": trade.floating_terms.day_count}
    pv = {"pay": 0.0, "receive": 0.0}
    accrued = {"pay": 0.0, "receive": 0.0}
    for row in priced.cashflows:
        rate = _shocked_rate(row, shock)
        scale = (rate / row.rate) if row.rate else (1.0 if rate == 0 else None)
        if scale is None:  # projected rate 0 with a non-zero shocked rate: cannot scale
            raise HETInputError(
                [
                    f"{label} {row.leg} period {row.period}: projected rate is 0; "
                    "the shock cannot be applied by scaling"
                ],
                "shock",
            )
        pv[row.side] += row.present_value * scale
        if row.accrual_start < valuation < row.accrual_end:
            fraction = _day_counter(day_count[row.leg]).yearFraction(
                _ql(row.accrual_start), _ql(valuation)
            )
            sign = -1.0 if row.side == "pay" else 1.0
            accrued[row.side] += sign * row.notional * rate * fraction
    pay_leg = "fixed" if trade.fixed_leg_side == "pay" else "floating"
    total = pv["pay"] + pv["receive"]
    if not shock and abs(total - priced.npv) > 1e-6:
        raise HETInputError(
            [f"{label}: leg PVs {total} do not add up to the engine NPV {priced.npv}"], "valuation"
        )
    return SwapValuation(
        label=label,
        trade_inputs=trade_inputs,
        priced=priced,
        pay_leg=pay_leg,
        pv_pay=pv["pay"],
        pv_receive=pv["receive"],
        npv=total,
        accrued_pay=accrued["pay"],
        accrued_receive=accrued["receive"],
        shock=shock,
    )
