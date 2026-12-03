"""The HET result as JSON for the screen: every number is the engine's (``HETResult``).

The schedule rows, reset rates and discount factors are built by the same functions as
the Excel workbook (``services.het.workbook``), so the screen and the file agree.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Optional

from services.het.contract import HETResult, OffsetResult, SwapValuation
from services.het.engine import EFFECTIVE_RANGE
from services.het.loan_inputs import loan_to_fields
from services.het.workbook import _index_name, _projected, _reset_dates, _schedule

SCHEDULE_VIEWS = (
    ("hedging_instrument", "Hedging Instrument", None, "actual"),
    ("hi_plus5", "HI +5%", "actual+5%", "actual"),
    ("hi_minus5", "HI -5%", "actual-5%", "actual"),
    ("hypo", "Hypo", None, "hypothetical"),
    ("hypo_plus5", "Hypo +5%", "hypothetical+5%", "hypothetical"),
    ("hypo_minus5", "Hypo -5%", "hypothetical-5%", "hypothetical"),
)


def _json(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    return value


def _effective(ratio: Optional[float]) -> Optional[bool]:
    return None if ratio is None else EFFECTIVE_RANGE[0] <= ratio <= EFFECTIVE_RANGE[1]


def _offset(o: OffsetResult) -> Dict[str, Any]:
    return {
        "derivative_start": o.derivative_start,
        "derivative_end": o.derivative_end,
        "derivative_change": o.derivative_change,
        "hypothetical_start": o.hypothetical_start,
        "hypothetical_end": o.hypothetical_end,
        "hypothetical_change": o.hypothetical_change,
        "ratio": o.ratio,
        "effective": _effective(o.ratio),
    }


def _valuation(v: SwapValuation) -> Dict[str, Any]:
    return {
        "label": v.label,
        "pay_leg": v.pay_leg,
        "pv_pay": v.pv_pay,
        "pv_receive": v.pv_receive,
        "npv": v.npv,
        "accrued_pay": v.accrued_pay,
        "accrued_receive": v.accrued_receive,
        "net_accrued": v.net_accrued,
        "clean": v.clean,
        "shock": v.shock,
    }


def swap_terms(trade_inputs: Dict[str, Any]) -> Dict[str, Any]:
    """The IRS trade as the screen describes it."""
    trade, fx, fl = trade_inputs["trade"], trade_inputs["fixed_leg"], trade_inputs["floating_leg"]
    sched = (trade_inputs.get("notional") or {}).get("schedule") or []
    ccy = trade["currency"]
    return {
        "trade_id": trade.get("trade_id"),
        "currency": ccy,
        "notional": float(sched[0]["notional"]) if sched else float(trade["notional"]),
        "amortising": len({float(r["notional"]) for r in sched}) > 1,
        "effective_date": trade["effective_date"],
        "maturity_date": trade["maturity_date"],
        "valuation_date": trade["valuation_date"],
        "fixed_direction": fx["direction"],
        "fixed_rate_percent": float(fx["rate_percent"]),
        "fixed_day_count": fx["day_count"],
        "fixed_frequency": fx["payment_frequency"],
        "floating_direction": fl["direction"],
        "floating_index": _index_name(ccy, fl["benchmark"]),
        "floating_tenor": fl.get("index_tenor"),
        "floating_spread_bp": fl.get("spread_bp") or 0,
        "floating_day_count": fl["day_count"],
        "floating_frequency": fl["payment_frequency"],
    }


def _schedule_view(v: SwapValuation) -> Dict[str, Any]:
    rows = _schedule(v)
    fixed_pays = v.pay_leg == "fixed"
    return {
        "valuation": _valuation(v),
        "fixed_side": "pay" if fixed_pays else "receive",
        "rows": rows,
        "fixed_pv_total": sum(r["fixed"]["pv"] for r in rows),
        "floating_pv_total": sum(r["floating"]["pv"] for r in rows),
    }


def result_to_dict(res: HETResult, irs_source: str = "") -> Dict[str, Any]:
    a, h = res.actual, res.hypothetical
    out: Dict[str, Any] = {
        "method": res.method,
        "steps_run": list(res.steps_run),
        "designation_date": res.designation_date,
        "reporting_date": res.reporting_date,
        "test_case": res.test_case,
        "irs_source": irs_source,
        "effective_range": list(EFFECTIVE_RANGE),
        "loan": loan_to_fields(res.loan),
        "hedged_amount": res.loan.hedged_amount,
        "actual_terms": swap_terms(a.trade_inputs),
        "hypothetical_terms": swap_terms(h.trade_inputs),
        "critical_terms": {
            "passed": res.critical_terms.passed,
            "checks": [
                {
                    "term": c.term,
                    "loan": c.loan,
                    "derivative": c.derivative,
                    "status": c.status,
                    "note": c.note,
                }
                for c in res.critical_terms.checks
            ],
        },
        "valuations": {"actual": _valuation(a), "hypothetical": _valuation(h)},
        "retrospective": _offset(res.retrospective) if res.retrospective else None,
        "prospective": {k: _offset(o) for k, o in res.prospective.items()},
        "regression": None,
        "notes": list(res.notes),
    }
    reg = res.regression
    if reg is not None:
        out["regression"] = {
            "status": reg.status,
            "passed": reg.passed,
            "reason": reg.reason,
            "slope": reg.slope,
            "intercept": reg.intercept,
            "r_squared": reg.r_squared,
            "p_value": reg.p_value,
            "multiple_r": reg.multiple_r,
            "adjusted_r_squared": reg.adjusted_r_squared,
            "standard_error": reg.standard_error,
            "observations": reg.n,
            "checks": [{"criterion": c, "value": v, "passed": ok} for c, v, ok in reg.checks],
            "coefficients": [
                dict(
                    zip(
                        ("name", "value", "std_error", "t_stat", "p_value", "lower_95", "upper_95"),
                        row,
                    )
                )
                for row in reg.coefficient_table()
            ],
            "points": [
                {
                    "shock": p.shock,
                    "x": p.hypothetical_change,
                    "y": p.derivative_change,
                    "fitted": reg.fitted(p.hypothetical_change),
                }
                for p in reg.points
            ],
        }
    views: Dict[str, Any] = {}
    for key, title, shocked_key, base in SCHEDULE_VIEWS:
        v = getattr(res, base) if shocked_key is None else res.shocked.get(shocked_key)
        if v is not None:
            views[key] = {"title": title, **_schedule_view(v)}
    out["schedules"] = views
    resets = _reset_dates(a)
    out["reset_rates"] = [
        {"reset_date": resets[g["period"]], "rate_percent": (g["rate"] - (g["spread"] or 0)) * 100}
        for g in _projected(a, "floating")
        if g["period"] in resets and resets[g["period"]] <= res.reporting_date
    ]
    out["reset_rates_note"] = "" if resets else "daily compounded index: no single reset date"
    dfs: Dict[date, float] = {}
    for v in (a, h):
        for leg in ("fixed", "floating"):
            for row in _projected(v, leg):
                dfs.setdefault(row["payment_date"], row["df"])
    out["discount_factors"] = [
        {
            "date": d,
            "df": df,
            "zero_percent": (-math.log(df) / ((d - res.reporting_date).days / 365.0) * 100.0)
            if (d - res.reporting_date).days > 0 and df > 0
            else None,
        }
        for d, df in sorted(dfs.items())
    ]
    verdicts = [
        {"test": "Critical Terms Match", "passed": res.critical_terms.passed, "value": None}
    ]
    if res.retrospective:
        verdicts.append(
            {
                "test": "Retrospective",
                "passed": _effective(res.retrospective.ratio),
                "value": res.retrospective.ratio,
            }
        )
        for k, o in res.prospective.items():
            verdicts.append(
                {"test": f"Prospective {k}", "passed": _effective(o.ratio), "value": o.ratio}
            )
    if reg is not None:
        verdicts.append({"test": "Regression", "passed": reg.passed, "value": reg.slope})
    out["verdicts"] = verdicts
    out["overall_effective"] = all(v["passed"] is True for v in verdicts)
    return _json(out)
