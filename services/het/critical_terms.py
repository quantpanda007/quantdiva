"""Critical Terms Match: the loan's terms against the actual derivative's.

PROVISIONAL criteria (CTM_RULE) until the SME confirms them: the terms shown side by side
in the reference HET report (currency, amount, effective date, maturity, floating rate,
spread, payment frequency), plus day count and rate timing when the loan states a value
the comparison can use. Exact match; nothing is tolerated or inferred.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from services.het.contract import CriticalTermsResult, LoanDetails, TermCheck

CTM_RULE = (
    "PROVISIONAL: Critical Terms Match compares currency, hedged amount (notional x "
    "drawdown rate) against the swap's initial notional, effective date, maturity "
    "date, floating benchmark, spread (bp), payment frequency, and - when the loan "
    "states a recognised value - day count and arrear/advance. Exact match."
)

_FREQ = {
    "annual": "Annual",
    "a": "Annual",
    "yearly": "Annual",
    "semiannual": "Semiannual",
    "semi-annual": "Semiannual",
    "semi annual": "Semiannual",
    "sa": "Semiannual",
    "half-yearly": "Semiannual",
    "quarterly": "Quarterly",
    "q": "Quarterly",
    "monthly": "Monthly",
    "m": "Monthly",
}
_DAY_COUNTS = {
    "act/360": "ACT/360",
    "act/365": "ACT/365",
    "act/365f": "ACT/365",
    "30/360": "30/360",
}
_TIMING = {
    "arrear": "In Arrears",
    "arrears": "In Arrears",
    "in arrears": "In Arrears",
    "advance": "In Advance",
    "in advance": "In Advance",
}


def _norm(value: Any, table: Dict[str, str]) -> Optional[str]:
    if value is None:
        return None
    return table.get(str(value).strip().lower())


def _benchmark_matches(loan_value: str, swap_benchmark: str, currency: str) -> bool:
    a = " ".join(str(loan_value).upper().split())
    b = " ".join(str(swap_benchmark).upper().split())
    return a == b or a == f"{currency.upper()} {b}"


def critical_terms_match(loan: LoanDetails, actual_inputs: Dict[str, Any]) -> CriticalTermsResult:
    trade, floating = actual_inputs["trade"], actual_inputs["floating_leg"]
    schedule = actual_inputs["notional"]["schedule"]
    swap_notional = schedule[0]["notional"] if schedule else trade.get("notional")
    checks: List[TermCheck] = []

    def add(term, loan_value, swap_value, equal, note=""):
        checks.append(
            TermCheck(term, loan_value, swap_value, "Match" if equal else "Mismatch", note)
        )

    add(
        "Currency",
        loan.currency,
        trade["currency"],
        str(loan.currency).upper() == str(trade["currency"]).upper(),
    )
    add(
        "Hedged Amount",
        loan.hedged_amount,
        swap_notional,
        loan.hedged_amount is not None
        and swap_notional is not None
        and abs(loan.hedged_amount - float(swap_notional)) < 0.005,
    )
    add(
        "Effective Date",
        loan.effective_date,
        trade["effective_date"],
        loan.effective_date == trade["effective_date"],
    )
    add(
        "Maturity Date",
        loan.maturity_date,
        trade["maturity_date"],
        loan.maturity_date == trade["maturity_date"],
    )
    add(
        "Floating Rate",
        loan.coupon_benchmark,
        floating["benchmark"],
        _benchmark_matches(loan.coupon_benchmark, floating["benchmark"], trade["currency"]),
    )
    loan_spread = loan.spread_bp if loan.spread_bp is not None else None
    add(
        "Spread (bp)",
        loan_spread,
        floating.get("spread_bp"),
        loan_spread is not None
        and floating.get("spread_bp") is not None
        and abs(loan_spread - float(floating["spread_bp"])) < 1e-9,
    )
    add(
        "Payment Frequency",
        loan.repayment_frequency,
        floating["payment_frequency"],
        _norm(loan.repayment_frequency, _FREQ) == floating["payment_frequency"],
    )

    loan_dc = _norm(loan.day_count, _DAY_COUNTS)
    if loan_dc is None:
        checks.append(
            TermCheck(
                "Day Count",
                loan.day_count,
                floating["day_count"],
                "Not compared",
                "loan value is not a recognised day count",
            )
        )
    else:
        add("Day Count", loan.day_count, floating["day_count"], loan_dc == floating["day_count"])

    loan_timing = _norm(loan.arrear_advance, _TIMING)
    swap_timing = floating.get("rate_timing")
    if loan_timing is None or swap_timing is None:
        checks.append(
            TermCheck(
                "Arrear/Advance",
                loan.arrear_advance,
                swap_timing,
                "Not compared",
                "not stated on both" if loan_timing is None or swap_timing is None else "",
            )
        )
    else:
        add("Arrear/Advance", loan.arrear_advance, swap_timing, loan_timing == swap_timing)
    return CriticalTermsResult(checks)
