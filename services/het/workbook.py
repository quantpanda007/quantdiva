"""One HET workbook per test case, in the SME sample's sheet layout.

Sheets, in the SME sample's order:
  Hedge Effectiveness Summary | Hedging Instrument | HI + 5% | HI - 5% | Hypo | Hypo+5% |
  Hypo-5% | Reset rates | Discount factor | Notes (Optima addition)

The sample's hidden FIMMDA Spreads sheet is not produced (not used by the test).

Labels, cell positions, merges and number formats follow the SME sample's structure dump.
Every number is an engine result (``HETResult`` / ``SwapValuation`` / the engine's
cashflow rows); the SME sample's values are never used. Values are written as numbers,
not as the sample's formulas. Deliberate deviations (also listed on the Notes sheet):

* Schedules show the periods still to be paid on the valuation date (settled periods are
  left out). Principal Repayment of a row = the principal repaid on that row's payment date
  (outstanding of this period minus outstanding of the next; the last row repays the
  rest). Interest and discounted cash flows are shown as positive amounts; leg PVs as
  positive amounts with NPV = PV receive - PV pay (= the engine NPV).
* "Discounted Cash Flows (Interest)" = interest x discount factor (no principal exchange).
* "Discount Rate" = continuously compounded ACT/365F zero rate implied by the engine's
  discount factor.
* Reset Date: the trade's reset schedule; daily-compounded legs have no single reset date
  and show "Compounded".
* Shocked sheets keep the column totals under the discounted cash flow columns (J, Q),
  as on the Hedging Instrument sheet; the sample placed them in I and P.
* Cpty Value / BBG Value rows: labels only (external values, not supplied).
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from services.het.contract import HETResult, SwapValuation
from services.het.valuation import shocked_rate

ACC = '_(* #,##0_);_(* \\(#,##0\\);_(* "-"??_);_(@_)'
ACC2 = '_(* #,##0.00_);_(* \\(#,##0.00\\);_(* "-"??_);_(@_)'
ACC3 = '_(* #,##0.000_);_(* \\(#,##0.000\\);_(* "-"??_);_(@_)'
ACC4 = '_(* #,##0.0000_);_(* \\(#,##0.0000\\);_(* "-"??_);_(@_)'
DATE = "d-mmm-yy"
LIGHT = "DDEBF7"  # header fill
NAVY = "002060"

_FREQ_LONG = {
    "annual": "Annual",
    "semiannual": "Semi-Annual",
    "quarterly": "Quarterly",
    "monthly": "Monthly",
}
_FREQ_SHORT = {"annual": "A", "semiannual": "SA", "quarterly": "Q", "monthly": "M"}

DEVIATIONS = (
    "schedules show the periods still to be paid on the valuation date; settled periods "
    "are left out.",
    "Principal Repayment = principal repaid on the row's payment date (this period's "
    "outstanding minus the next period's; the last row repays the rest).",
    "interest, discounted cash flows and leg PVs are shown as positive amounts; NPV = PV "
    "receive - PV pay (= the engine NPV).",
    "Discounted Cash Flows (Interest) = interest x discount factor (no principal exchange).",
    "Discount Rate / Zero rate = continuously compounded ACT/365F rate implied by the "
    "engine's discount factor.",
    "Reset Date comes from the trade's reset schedule; daily-compounded legs show 'Compounded'.",
    "Hedging Instrument / Hypo sheets, cell B7 = the floating spread in %.",
    "shocked sheets keep the column totals under the discounted cash flow columns (J, Q).",
    "values are written as numbers (the SME sample uses formulas).",
    "Cpty Value / BBG Value: labels only (external values, not supplied).",
    "the SME sample's hidden FIMMDA Spreads sheet is not produced (not used by the test).",
    "Regression: the SME sample has no regression sheet; the 'Regression' sheet and the "
    "summary block from row 40 are Optima additions.",
)

SHEET_ORDER = [
    "Hedge Effectiveness Summary",
    "Hedging Instrument",
    "HI + 5%",
    "HI - 5%",
    "Hypo",
    "Hypo+5%",
    "Hypo-5%",
    "Reset rates",
    "Discount factor",
    "Regression",
    "Notes",
]


class ReportError(ValueError):
    pass


def _check_new(path, overwrite: bool) -> Path:
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        raise ReportError(f"{path}: must be .xlsx")
    if path.exists() and not overwrite:
        raise ReportError(f"{path} exists; not overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _index_name(ccy: str, benchmark: str) -> str:
    """'USD SOFR'; a label that already names the currency ('INR OIS') is kept."""
    return benchmark if str(benchmark).upper().startswith(ccy.upper()) else f"{ccy} {benchmark}"


def _fkey(text: Any) -> str:
    return str(text or "").lower().replace("-", "").replace(" ", "")


def _freq_long(text: Any) -> Any:
    return _FREQ_LONG.get(_fkey(text), text)


def _freq_short(text: Any) -> Any:
    return _FREQ_SHORT.get(_fkey(text), text)


class _S:
    """openpyxl styles, created once per workbook."""

    def __init__(self):
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

        thin = Side(style="thin")
        self.bold = Font(bold=True)
        self.white_bold = Font(bold=True, color="FFFFFF")
        self.fill = PatternFill(fill_type="solid", start_color=LIGHT, end_color=LIGHT)
        self.navy = PatternFill(fill_type="solid", start_color=NAVY, end_color=NAVY)
        self.border = Border(left=thin, right=thin, top=thin, bottom=thin)
        self.center = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _put(ws, ref, value, s: _S, fmt=None, bold=False, fill=False, border=False, navy=False):
    c = ws[ref]
    c.value = value
    if fmt:
        c.number_format = fmt
    if navy:
        c.font, c.fill = s.white_bold, s.navy
    else:
        if bold:
            c.font = s.bold
        if fill:
            c.fill = s.fill
    if border:
        c.border = s.border
    return c


def _widths(ws, widths: Dict[str, float]) -> None:
    for col, w in widths.items():
        ws.column_dimensions[col].width = w


# ── schedule rows ───────────────────────────────────────────────────────────────
def _projected(v: SwapValuation, leg: str) -> List[Dict[str, Any]]:
    from services.irs_outputs.excel_report import _leg_rows

    return [r for r in _leg_rows(v.priced, leg) if r["status"] == "Projected"]


def _reset_dates(v: SwapValuation) -> Dict[int, Any]:
    fl = v.trade_inputs["floating_leg"]
    if str(fl.get("compounding") or "").lower().startswith("daily"):
        return {}
    resets = (v.trade_inputs.get("resets") or {}).get("schedule") or []
    return {int(r["payment_period"]): r["reset_date"] for r in resets}


def _schedule(v: SwapValuation) -> List[Dict[str, Any]]:
    """One row per remaining payment date: fixed and floating leg values (shocked if v is)."""
    fixed, floating = _projected(v, "fixed"), _projected(v, "floating")
    if [r["payment_date"] for r in fixed] != [r["payment_date"] for r in floating]:
        raise ReportError(
            f"{v.label}: the legs do not pay on the same dates; the SME layout needs one "
            "row per common payment date"
        )
    vd = v.priced.valuation_date
    resets = _reset_dates(v)
    compounded = not resets and str(
        v.trade_inputs["floating_leg"].get("compounding") or ""
    ).lower().startswith("daily")
    out = []
    for i, (f, g) in enumerate(zip(fixed, floating)):
        rate = shocked_rate(g["rate"], g["spread"], v.shock)
        scale = (rate / g["rate"]) if g["rate"] else 1.0
        df = f["df"]
        t = (f["payment_date"] - vd).days / 365.0
        zero = (-math.log(df) / t * 100.0) if t > 0 and df > 0 else None

        def repay(rows, k=i):
            nxt = rows[k + 1]["notional"] if k + 1 < len(rows) else 0.0
            return rows[k]["notional"] - nxt

        out.append(
            {
                "payment_date": f["payment_date"],
                "start": f["accrual_start"],
                "end": f["accrual_end"],
                "zero": zero,
                "df": df,
                "fixed": {
                    "repay": repay(fixed),
                    "outstanding": f["notional"],
                    "interest": abs(f["amount"]),
                    "pv": abs(f["pv"]),
                },
                "floating": {
                    "reset": "Compounded" if compounded else resets.get(g["period"]),
                    "rate": rate * 100.0,
                    "repay": repay(floating),
                    "outstanding": g["notional"],
                    "interest": abs(g["amount"] * scale),
                    "pv": abs(g["pv"] * scale),
                },
            }
        )
    return out


# ── instrument sheets ───────────────────────────────────────────────────────────
def _instrument_sheet(wb, title: str, v: SwapValuation, res: HETResult, s: _S) -> None:
    ws = wb.create_sheet(title)
    main = title == "Hedging Instrument"
    # summary block columns: Hedging Instrument I/J + L/M; the other sheets H/I + K/L
    lab, val_, acl, acv = ("I", "J", "L", "M") if main else ("H", "I", "K", "L")
    _widths(
        ws,
        {
            "A": 18.73,
            "B": 17.0,
            "C": 11.54,
            "D": 17.54 if main else 15.0,
            "E": 15.0,
            "F": 15.27,
            "G": 15.27,
            "H": 22.54,
            "I": 28.82 if main else 12.82,
            "J": 16.27,
            "K": 16.27,
            "L": 16.27,
            "M": 14.54,
            "N": 14.54,
            "O": 13.82,
            "P": 16.0,
            "Q": 19.18,
            "R": 16.27,
        },
    )
    ti = v.trade_inputs
    trade, fx, fl = ti["trade"], ti["fixed_leg"], ti["floating_leg"]
    ccy = trade["currency"]
    fixed_pays = v.pay_leg == "fixed"
    fdir, gdir = ("Pay", "Rec") if fixed_pays else ("Rec", "Pay")
    index = _index_name(ccy, fl["benchmark"])
    sched = (ti.get("notional") or {}).get("schedule") or []
    initial = float(sched[0]["notional"]) if sched else float(trade["notional"])

    _put(ws, "A1", "Contract", s, bold=True)
    ws.merge_cells("A2:E2")
    _put(ws, "A2", "Interest Rate Swap", s, bold=True, fill=True, border=True)

    pv_pay, pv_rec = abs(v.pv_pay), abs(v.pv_receive)
    acc_pay, acc_rec = abs(v.accrued_pay), abs(v.accrued_receive)
    first, second = (
        (("Pay", pv_pay), ("Receive", pv_rec))
        if main or fixed_pays
        else (("Rec", pv_rec), ("Pay", pv_pay))
    )
    summary = [
        (f"PV of {first[0]} Leg", first[1]),
        (f"PV of {second[0]} Leg", second[1]),
        ("Net Present Value - MTM", v.npv),
        ("Accrued", v.net_accrued),
        ("Clean MTM", v.clean),
    ]
    for r, (label, value) in enumerate(summary, start=2):
        _put(ws, f"{lab}{r}", label, s, bold=True, fill=True, border=True)
        _put(ws, f"{val_}{r}", value, s, ACC, bold=True, border=True)
    ws.merge_cells(f"{acl}3:{chr(ord(acl) + 1)}3")
    _put(ws, f"{acl}3", "ACCRUAL", s, bold=True, fill=True, border=True)
    acc_rows = (
        [("Pay", acc_pay), ("Rec", acc_rec)]
        if fixed_pays or main
        else [("Rec", acc_rec), ("Pay", acc_pay)]
    )
    for r, (label, value) in enumerate(acc_rows + [("Net", v.net_accrued)], start=4):
        _put(ws, f"{acl}{r}", label, s, bold=(label == "Net"), fill=(label == "Net"), border=True)
        _put(ws, f"{acv}{r}", value, s, ACC, bold=(label == "Net"), border=True)

    pay_dcc = fx["day_count"] if fixed_pays else fl["day_count"]
    rec_dcc = fl["day_count"] if fixed_pays else fx["day_count"]
    head = [
        ("A3", "Principal (Pay)", "B3", initial, ACC2),
        ("A4", "Drawdown Rate", "B4", res.loan.drawdown_rate, ACC2),
        ("A5", "Principal (Rec)", "B5", initial, ACC2),
        ("A6", fdir, "B6", float(fx["rate_percent"]), ACC4),
        ("A7", f"{gdir} : {index}", "B7", (fl.get("spread_bp") or 0) / 100.0, ACC2),
        ("A8", "Effective Date", "B8", trade["effective_date"], DATE),
        ("A9", "Maturity Date" if main else "End Date", "B9", trade["maturity_date"], DATE),
        ("A10", "Pricing Date", "B10", trade["valuation_date"], DATE),
    ]
    for lref, label, vref, value, fmt in head:
        _put(ws, lref, label, s, bold=True, fill=True, border=True)
        _put(ws, vref, value, s, fmt, bold=True, fill=True)
    for ref in ("C3", "C5"):
        _put(ws, ref, ccy, s, bold=True, fill=True)
    _put(ws, "C6", "%", s, bold=True, fill=True)
    side_terms = [
        ("D3", "PAY DCC", "E3", pay_dcc),
        ("D5", "REC DCC", "E5", rec_dcc),
        (
            "D6",
            "Pay Frequency",
            "E6",
            _freq_long(fx["payment_frequency"] if fixed_pays else fl["payment_frequency"]),
        ),
        (
            "D7",
            "Rec Frequency",
            "E7",
            _freq_long(fl["payment_frequency"] if fixed_pays else fx["payment_frequency"]),
        ),
        ("D10", "First Coupon Date", "E10", sched[0]["payment_date"] if sched else None),
    ]
    for lref, label, vref, value in side_terms:
        _put(ws, lref, label, s, bold=True, fill=True)
        _put(ws, vref, value, s, DATE if isinstance(value, date) else None, bold=True, fill=True)

    ws.merge_cells("A12:B12")
    _put(ws, "A12", "Interest Rate Swap", s, bold=True, fill=True)
    ws.merge_cells("A13:C13")
    _put(ws, "A13", "Dates", s, bold=True, fill=True, border=True)
    left_end, right_start = ("J", "K") if main else ("I", "J")
    ws.merge_cells(f"D13:{left_end}13")
    ws.merge_cells(f"{right_start}13:Q13")
    _put(
        ws,
        "D13",
        f"{fdir.upper() if fixed_pays else fdir} FIX Side",
        s,
        bold=True,
        fill=True,
        border=True,
    )
    _put(
        ws,
        f"{right_start}13",
        f"{gdir.upper() if fixed_pays else gdir} FLOAT Side",
        s,
        bold=True,
        fill=True,
        border=True,
    )
    fixed_int = "Interest Payment" if fdir == "Pay" else "Interest Received"
    fixed_tot = (
        "Interest Payment and Principal" if fdir == "Pay" else ("Interest Receivable and Principal")
    )
    float_int = "Interest Received" if gdir == "Rec" else "Interest Payment"
    float_tot = (
        "Interest Receivable and Principal" if gdir == "Rec" else ("Interest Payment and Principal")
    )
    shock_label = "Forward Rate" if not v.shock else f"Forward Rate*{1 + v.shock:.2f}"
    headers = [
        "Payment Date",
        "Start Date",
        "End Date",
        "Principal Repayment",
        "Outstanding Principal",
        fixed_int,
        fixed_tot,
        "Discount Rate",
        "Discount Factor",
        f"Discounted Cash Flows (Interest) in {ccy}",
        "Reset Date",
        shock_label,
        "Principal Repayment",
        "Outstanding Principal",
        float_int,
        float_tot,
        f"Discounted Cash Flows (Interest) in {ccy}",
    ]
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(14, c, h)
        cell.font, cell.fill, cell.border, cell.alignment = s.bold, s.fill, s.border, s.center
    ws.row_dimensions[14].height = 45

    rows = _schedule(v)
    r = 15
    for row in rows:
        f, g = row["fixed"], row["floating"]
        values = [
            (row["payment_date"], DATE),
            (row["start"], DATE),
            (row["end"], DATE),
            (f["repay"], ACC),
            (f["outstanding"], ACC),
            (f["interest"], ACC),
            (f["interest"] + f["repay"], ACC),
            (row["zero"], ACC3),
            (row["df"], "0.0000"),
            (f["pv"], ACC),
            (g["reset"], DATE if isinstance(g["reset"], date) else None),
            (g["rate"], ACC4),
            (g["repay"], ACC),
            (g["outstanding"], ACC),
            (g["interest"], ACC),
            (g["interest"] + g["repay"], ACC),
            (g["pv"], ACC),
        ]
        for c, (value, fmt) in enumerate(values, start=1):
            cell = ws.cell(r, c, value)
            cell.border = s.border
            if fmt:
                cell.number_format = fmt
            if c in (10, 17):
                cell.fill = s.fill
        r += 1
    tot = r + 1
    fixed_pv = sum(x["fixed"]["pv"] for x in rows)
    float_pv = sum(x["floating"]["pv"] for x in rows)
    for col, value in (("J", fixed_pv), ("Q", float_pv)):
        _put(ws, f"{col}{tot}", value, s, ACC, bold=True, fill=True, border=True)

    pv_fixed_label, pv_float_label = (
        ("PV of Pay Leg", "PV of Receive Leg") if fixed_pays else ("PV of Rec Leg", "PV of Pay Leg")
    )
    block = [
        (pv_fixed_label, fixed_pv),
        (pv_float_label, float_pv),
        ("Net Present Value ", v.npv),
    ]
    for i, (label, value) in enumerate(block, start=tot + 1):
        _put(ws, f"A{i}", label, s, bold=True, fill=True)
        _put(ws, f"B{i}", value, s, ACC, bold=True, fill=True)
    _put(ws, f"A{tot + 4}", "Cpty Value", s, bold=True, fill=True)
    if main:
        _put(ws, f"A{tot + 5}", "BBG Value", s, bold=True, fill=True)


# ── summary ─────────────────────────────────────────────────────────────────────
def _summary_sheet(ws, res: HETResult, s: _S) -> None:
    _widths(
        ws,
        {
            "A": 31.82,
            "B": 36.0,
            "C": 9.18,
            "D": 45.73,
            "E": 25.27,
            "F": 6.18,
            "G": 44.45,
            "H": 25.27,
            "I": 8.82,
            "J": 9.18,
        },
    )
    loan, a, h = res.loan, res.actual, res.hypothetical
    ai, hi = a.trade_inputs, h.trade_inputs
    ccy = ai["trade"]["currency"]
    as_on = res.reporting_date.strftime("%d %B %Y").lstrip("0")
    as_on_c = res.reporting_date.strftime("%d %B, %Y").lstrip("0")
    fixed_pays = a.pay_leg == "fixed"

    ws.merge_cells("A1:D1")
    _put(
        ws, "A1", f"Hedge Effectiveness Testing as on {as_on}", s, bold=True, fill=True, border=True
    )
    _put(ws, "A2", "Designation date: ", s, bold=True, border=True)
    _put(ws, "B2", res.designation_date, s, DATE, fill=True, border=True)
    for rng, text in (("D4:E4", "Actual Derivative Terms"), ("G4:H4", "Hedge Item")):
        ws.merge_cells(rng)
        _put(ws, rng[:2], text, s, bold=True, fill=True, border=True)
    ws.merge_cells("D5:E5")
    _put(ws, "D5", "Interest Rate Swap", s, bold=True)
    for rng, text in (("A6:B6", "Loan Terms"), ("D6:E6", None), ("G6:H6", "Hypo Derivative Terms")):
        ws.merge_cells(rng)
        if text:
            _put(ws, rng[:2], text, s, navy=True, border=True)

    a_sched = ai["notional"]["schedule"]
    h_sched = hi["notional"]["schedule"]
    a_outstanding = _projected(a, "fixed")[0]["notional"] if _projected(a, "fixed") else 0.0
    h_outstanding = _projected(h, "fixed")[0]["notional"] if _projected(h, "fixed") else 0.0
    index = _index_name(ccy, ai["floating_leg"]["benchmark"])
    fixed_rate = float(ai["fixed_leg"]["rate_percent"]) / 100.0

    def spread(bp):
        return "NIL" if not bp else bp / 10000.0

    blocks = {
        "A": [
            ("CCY ", loan.currency, None),
            ("Total Amount", loan.notional, ACC),
            ("Hedged Amount", loan.hedged_amount, ACC),
            ("Effective Date", loan.effective_date, DATE),
            ("Maturity", loan.maturity_date, DATE),
            ("Rate", loan.coupon_benchmark, None),
            ("Spread", loan.spread_bp / 10000.0 if loan.spread_bp is not None else "-", "0.00%"),
            ("Payment Frequency", _freq_short(loan.repayment_frequency), None),
        ],
        "D": [
            ("CCY", ccy, None),
            (
                "Original Notional ",
                float(a_sched[0]["notional"]) if a_sched else float(ai["trade"]["notional"]),
                ACC,
            ),
            ("Outstanding Notional", a_outstanding, ACC),
            ("Effective Date", ai["trade"]["effective_date"], DATE),
            ("Maturity", ai["trade"]["maturity_date"], DATE),
            ("Pay Fixed Rate " if fixed_pays else "Rec Fixed Rate ", fixed_rate, "0.00%"),
            ("Rec Floating Rate " if fixed_pays else "Pay Floating Rate ", index, None),
            ("Spread", spread(ai["floating_leg"]["spread_bp"]), "0.00%"),
            ("Payment Frequency", _freq_short(ai["floating_leg"]["payment_frequency"]), None),
        ],
        "G": [
            ("CCY", ccy, None),
            ("Hedge Inception date", res.designation_date, DATE),
            (
                "Notional",
                float(h_sched[0]["notional"]) if h_sched else float(hi["trade"]["notional"]),
                ACC,
            ),
            ("Outstanding Notional", h_outstanding, ACC),
            ("Effective Date", hi["trade"]["effective_date"], DATE),
            ("Maturity", hi["trade"]["maturity_date"], DATE),
            ("Rec Fixed Rate " if fixed_pays else "Pay Fixed Rate ", fixed_rate, "0.000%"),
            ("Pay Floating Rate " if fixed_pays else "Rec Floating Rate ", index, None),
            ("Spread", spread(hi["floating_leg"]["spread_bp"]), "0.00%"),
            ("Payment Frequency", _freq_short(hi["floating_leg"]["payment_frequency"]), None),
        ],
    }
    for col, items in blocks.items():
        vcol = chr(ord(col) + 1)
        for r, (label, value, fmt) in enumerate(items, start=7):
            _put(ws, f"{col}{r}", label, s, fill=True, border=True)
            _put(ws, f"{vcol}{r}", value, s, fmt, fill=True)

    sections = [
        ("A17:I18", f"Retrospective Testing as on {as_on_c}", 19),
        ("A26:I27", f"Prospective Testing as on {as_on_c}", 28),
    ]
    for rng, text, hdr in sections:
        ws.merge_cells(rng)
        _put(ws, rng.split(":")[0], text, s, bold=True, fill=True)
        for rng2, t2 in (
            (f"D{hdr}:E{hdr + 1}", "Derivative"),
            (f"G{hdr}:H{hdr + 1}", "Hypothetical Derivative"),
        ):
            ws.merge_cells(rng2)
            _put(ws, rng2.split(":")[0], t2, s, bold=True)
            ws[rng2.split(":")[0]].alignment = s.center

    if res.retrospective is None:
        _put(ws, "A21", "Dollar Offset", s, fill=True)
        _put(ws, "B21", f"Not performed (method: {res.method})", s)
        _put(ws, "A30", f"Not performed (method: {res.method})", s)
        return

    def ratio(o):
        return "n/a" if o.ratio is None else o.ratio

    ro = res.retrospective
    _put(ws, "A21", "Dollar Offset", s, fill=True)
    _put(ws, "A22", "Hedge Effective Ratio", s, bold=True, fill=True, border=True)
    _put(ws, "B22", ratio(ro), s, "0%", bold=True, border=True)
    retro = [
        (21, "Fair Value as at the designation date", ro.derivative_start, ro.hypothetical_start),
        (22, "Fair Value as at the reporting date", ro.derivative_end, ro.hypothetical_end),
        (24, f"Change in Fair value ({ccy})", ro.derivative_change, ro.hypothetical_change),
    ]
    for r, label, dv, hv in retro:
        total = r == 24
        for lc, vc, value in (("D", "E", dv), ("G", "H", hv)):
            _put(ws, f"{lc}{r}", label, s, bold=total, fill=True, border=True)
            _put(ws, f"{vc}{r}", value, s, ACC, bold=True, fill=total)

    for top, key, title in ((30, "+5%", "After shock of 5%"), (35, "-5%", "After Shock - 5%")):
        o = res.prospective[key]
        _put(ws, f"A{top}", title, s, fill=True)
        _put(ws, f"A{top + 1}", "Hedge Effective Ratio", s, bold=True, fill=True, border=True)
        _put(ws, f"B{top + 1}", ratio(o), s, "0.00%", bold=True, border=True)
        lines = [
            (top, "Fair Value as at the reporting date", o.derivative_start, o.hypothetical_start),
            (
                top + 1,
                f"Fair value shocked by {key} as at testing date",
                o.derivative_end,
                o.hypothetical_end,
            ),
            (top + 3, f"Change in Fair value ({ccy})", o.derivative_change, o.hypothetical_change),
        ]
        for r, label, dv, hv in lines:
            total = r == top + 3
            for lc, vc, value in (("D", "E", dv), ("G", "H", hv)):
                _put(ws, f"{lc}{r}", label, s, bold=total, fill=True, border=True)
                _put(ws, f"{vc}{r}", value, s, ACC, bold=True, fill=total)

    reg = res.regression
    if reg is None:
        return
    ws.merge_cells("A40:I41")
    _put(
        ws,
        "A40",
        f"Regression Analysis as on {as_on_c} (simulated scenarios)",
        s,
        bold=True,
        fill=True,
    )
    rows = [("Result", reg.status.split(" (")[0])]
    if reg.slope is not None:
        rows += [
            ("R-squared", reg.r_squared, "0.0000"),
            ("Slope", reg.slope, "0.0000"),
            ("Intercept", reg.intercept, ACC2),
            ("Slope p-value", reg.p_value, "0.00E+00"),
            ("Observations", len(reg.points), "0"),
        ]
    for r, row in enumerate(rows, start=43):
        label, value, fmt = (row + (None,))[:3]
        _put(ws, f"A{r}", label, s, bold=(label == "Result"), fill=True, border=True)
        cell = _put(ws, f"B{r}", value, s, fmt, bold=(label == "Result"), border=True)
        if label == "Result":
            _verdict_style(cell, reg.passed)
    _put(ws, f"A{43 + len(rows) + 1}", "Details and assumptions: 'Regression' sheet.", s)


GOOD_FILL, GOOD_FONT = "C6EFCE", "006100"
BAD_FILL, BAD_FONT = "FFC7CE", "9C0006"


def _verdict_style(cell, ok: Optional[bool], size: int = 11) -> None:
    from openpyxl.styles import Font, PatternFill

    if ok is None:
        return
    fill, font = (GOOD_FILL, GOOD_FONT) if ok else (BAD_FILL, BAD_FONT)
    cell.fill = PatternFill(fill_type="solid", start_color=fill, end_color=fill)
    cell.font = Font(bold=True, color=font, size=size)


def _band(ws, rng: str, text: str, s: _S, navy: bool = False) -> None:
    ws.merge_cells(rng)
    c = ws[rng.split(":")[0]]
    c.value = text
    c.font = s.white_bold if navy else s.bold
    c.fill = s.navy if navy else s.fill
    if not navy:
        c.alignment = s.center


def _tidy(value: float) -> float:
    """Residuals below a hundredth of a unit are floating-point noise: shown as 0."""
    return 0.0 if abs(value) < 1e-6 else value


def _regression_sheet(wb, res: HETResult, s: _S) -> None:
    from openpyxl.chart import Reference, ScatterChart, Series
    from openpyxl.styles import Alignment, Font

    from services.het.regression import ASSUMPTIONS, P_MAX, R2_MIN, SLOPE_RANGE

    ws = wb.create_sheet("Regression")
    ws.sheet_view.showGridLines = False
    _widths(
        ws,
        {
            "A": 22,
            "B": 15,
            "C": 20,
            "D": 20,
            "E": 18,
            "F": 18,
            "G": 3,
            "H": 16,
            "I": 16,
            "J": 16,
            "K": 16,
            "L": 16,
            "M": 16,
        },
    )
    ccy = res.actual.trade_inputs["trade"]["currency"]
    as_on = res.reporting_date.strftime("%d %B %Y").lstrip("0")
    reg = res.regression

    _band(
        ws,
        "A1:M1",
        f"Regression Analysis  |  {res.loan.optima_id} ({res.test_case})  |  as on {as_on}",
        s,
        navy=True,
    )
    ws.row_dimensions[1].height = 22
    ws["A1"].font = Font(bold=True, color="FFFFFF", size=13)
    if reg is None:
        _put(ws, "A3", f"Not performed (method: {res.method}).", s, bold=True)
        return
    ws["A2"] = (
        "Ordinary least squares on simulated scenarios: change in the derivative's fair value "
        "(y) regressed on change in the hypothetical derivative's fair value (x)."
    )
    ws["A2"].font = Font(italic=True, color="595959")

    # ── verdict and acceptance scorecard ──
    _band(ws, "A4:B4", "Overall result", s)
    ws.merge_cells("A5:B7")
    verdict = ws["A5"]
    if reg.slope is None:
        verdict.value = "NOT COMPUTABLE"
        verdict.font = Font(bold=True, size=14)
        ws["A8"] = reg.reason
    else:
        verdict.value = "HEDGE EFFECTIVE" if reg.passed else "NOT EFFECTIVE"
        _verdict_style(verdict, reg.passed, size=16)
    verdict.alignment = Alignment(horizontal="center", vertical="center")
    for row in ws["A5:B7"]:
        for c in row:
            c.border = s.border

    _band(ws, "C4:F4", "Acceptance criteria (all must hold)", s)
    for col, h in zip("CDEF", ["Test", "Criterion", "Result", "Pass"]):
        _put(ws, f"{col}5", h, s, bold=True, fill=True, border=True)
    if reg.slope is not None:
        crit = [
            (
                "Slope (b)",
                f"{SLOPE_RANGE[0]:.2f} to {SLOPE_RANGE[1]:.2f}",
                reg.slope,
                "0.0000",
                SLOPE_RANGE[0] <= reg.slope <= SLOPE_RANGE[1],
            ),
            ("R-squared", f">= {R2_MIN:.2f}", reg.r_squared, "0.0000", reg.r_squared >= R2_MIN),
            ("Slope p-value", f"< {P_MAX:.2f}", reg.p_value, "0.00E+00", reg.p_value < P_MAX),
        ]
        for r, (test, criterion, value, fmt, ok) in enumerate(crit, start=6):
            _put(ws, f"C{r}", test, s, bold=True, border=True)
            _put(ws, f"D{r}", criterion, s, border=True)
            _put(ws, f"E{r}", value, s, fmt, bold=True, border=True)
            cell = _put(ws, f"F{r}", "PASS" if ok else "FAIL", s, border=True)
            _verdict_style(cell, ok)
            cell.alignment = Alignment(horizontal="center")

    if reg.slope is None:
        return

    # ── fitted equation ──
    sign = "+" if reg.slope >= 0 else "-"
    ws["A10"] = "Fitted line"
    ws["A10"].font = s.bold
    ws["B10"] = f"y = {reg.intercept:,.2f} {sign} {abs(reg.slope):.4f} x"
    ws["B10"].font = Font(bold=True, size=12, color="1F4E79")
    ws["E10"] = (
        f"A {ccy} 1 change in the hypothetical is offset by {abs(reg.slope):.4f} change in "
        "the derivative (ideal: -1)."
    )
    ws["E10"].font = Font(italic=True, color="595959")

    # ── regression statistics ──
    _band(ws, "A12:B12", "Regression statistics", s)
    stats_rows = [
        ("Multiple R", reg.multiple_r, "0.0000"),
        ("R-squared", reg.r_squared, "0.0000"),
        ("Adjusted R-squared", reg.adjusted_r_squared, "0.0000"),
        (f"Standard error ({ccy})", reg.standard_error, ACC2),
        ("Observations", reg.n, "0"),
    ]
    for r, (label, value, fmt) in enumerate(stats_rows, start=13):
        _put(ws, f"A{r}", label, s, border=True)
        _put(ws, f"B{r}", value, s, fmt, border=True)

    # ── coefficients ──
    _band(ws, "C12:I12", "Coefficients", s)
    heads = ["", "Coefficient", "Standard error", "t stat", "p-value", "Lower 95%", "Upper 95%"]
    cols = ["C", "D", "E", "F", "G", "H", "I"]
    ws.column_dimensions["G"].width = 14
    for col, h in zip(cols, heads):
        _put(ws, f"{col}13", h, s, bold=True, fill=True, border=True)
    fmts = [None, "0.0000", "0.00E+00", "0.00", "0.00E+00", "0.0000", "0.0000"]
    for r, row in enumerate(reg.coefficient_table(), start=14):
        slope_row = row[0].startswith("Slope")
        for col, value, fmt in zip(cols, row, fmts):
            if col == "D" and not slope_row:
                fmt = ACC2
            if col in ("H", "I") and not slope_row:
                fmt = ACC2
            if value is None:
                value = "n/a (exact fit)"
            cell = _put(ws, f"{col}{r}", value, s, fmt, bold=slope_row, border=True)
            if slope_row:
                cell.fill = s.fill
    ws["C17"] = "Slope row is the hedge ratio tested above; the intercept should be close to 0."
    ws["C17"].font = Font(italic=True, color="595959")

    # ── observations ──
    top = 20
    _band(ws, f"A{top}:F{top}", f"Scenario observations ({ccy})", s)
    heads = [
        "Scenario",
        "Index shock",
        "x: change in Hypo FV",
        "y: change in Derivative FV",
        "Fitted y",
        "Residual",
    ]
    for c, h in enumerate(heads, start=1):
        cell = ws.cell(top + 1, c, h)
        cell.font, cell.fill, cell.border, cell.alignment = s.bold, s.fill, s.border, s.center
    ws.row_dimensions[top + 1].height = 30
    first = top + 2
    for i, p in enumerate(reg.points):
        fitted = reg.fitted(p.hypothetical_change)
        values = [
            (i + 1, "0"),
            (p.shock, "+0.0%;-0.0%"),
            (p.hypothetical_change, ACC),
            (p.derivative_change, ACC),
            (fitted, ACC),
            (_tidy(p.derivative_change - fitted), ACC2),
        ]
        for c, (value, fmt) in enumerate(values, start=1):
            cell = ws.cell(first + i, c, value)
            cell.number_format, cell.border = fmt, s.border
            if c == 1:
                cell.alignment = Alignment(horizontal="center")
    last = first + reg.n - 1

    # ── chart: observations and fitted line ──
    chart = ScatterChart()
    chart.title = "Change in fair value: derivative vs hypothetical"
    chart.style = 13
    chart.x_axis.title = f"Hypothetical ({ccy})"
    chart.y_axis.title = f"Derivative ({ccy})"
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    chart.x_axis.number_format = "#,##0"
    chart.y_axis.number_format = "#,##0"
    xs = Reference(ws, min_col=3, min_row=first, max_row=last)
    obs = Series(Reference(ws, min_col=4, min_row=first, max_row=last), xs, title="Scenarios")
    obs.marker.symbol = "circle"
    obs.marker.size = 7
    obs.marker.graphicalProperties.solidFill = "1F4E79"
    obs.marker.graphicalProperties.line.solidFill = "1F4E79"
    obs.graphicalProperties.line.noFill = True
    line = Series(Reference(ws, min_col=5, min_row=first, max_row=last), xs, title="Fitted line")
    line.marker.symbol = "none"
    line.graphicalProperties.line.solidFill = "C00000"
    line.graphicalProperties.line.width = 19050
    chart.series.extend([obs, line])
    chart.legend.position = "b"
    chart.height, chart.width = 10, 17
    ws.add_chart(chart, f"H{top}")

    # ── assumptions ──
    r = last + 3
    _band(ws, f"A{r}:M{r}", "Assumptions (PROVISIONAL, pending SME sign-off)", s)
    for i, text in enumerate(ASSUMPTIONS, start=1):
        ws.merge_cells(f"A{r + i}:M{r + i}")
        ws[f"A{r + i}"] = f"{i}. {text}"
        ws[f"A{r + i}"].alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r + i].height = 30
    ws.freeze_panes = "A3"


# ── market data sheets ──────────────────────────────────────────────────────────
def _reset_sheet(wb, res: HETResult, s: _S) -> None:
    ws = wb.create_sheet("Reset rates")
    _widths(ws, {"A": 14.18, "B": 12.0})
    a = res.actual
    fl = a.trade_inputs["floating_leg"]
    ccy = a.trade_inputs["trade"]["currency"]
    vd = res.reporting_date
    _put(ws, "A1", "Valuation date", s, bold=True, border=True)
    _put(ws, "B1", vd, s, DATE, bold=True, border=True)
    _put(
        ws,
        "A3",
        f"{_index_name(ccy, fl['benchmark'])} {fl.get('index_tenor') or ''}".strip(),
        s,
        bold=True,
    )
    _put(ws, "A4", "Reset date", s, bold=True, border=True)
    _put(ws, "B4", "Reset rates", s, bold=True, border=True)
    resets = _reset_dates(a)
    rows = []
    for g in _projected(a, "floating"):
        reset = resets.get(g["period"])
        if reset is not None and reset <= vd:
            rows.append((reset, (g["rate"] - (g["spread"] or 0.0)) * 100.0))
    r = 5
    for reset, rate in rows:
        _put(ws, f"A{r}", reset, s, DATE, border=True)
        _put(ws, f"B{r}", rate, s, "0.0000", border=True)
        r += 1
    if not rows:
        reason = (
            "daily compounded index: no single reset date"
            if not resets
            else "no reset on or before the valuation date in the remaining periods"
        )
        _put(ws, "A5", f"None ({reason})", s)
    _put(
        ws,
        f"A{max(r, 6) + 1}",
        "Reset rate = index rate of the period (rate excluding spread), %.",
        s,
    )


def _discount_sheet(wb, res: HETResult, s: _S) -> None:
    ws = wb.create_sheet("Discount factor")
    _widths(ws, {"A": 13.27, "B": 14.45, "C": 12.0})
    vd = res.reporting_date
    _put(ws, "A1", "Valuation date", s, bold=True, border=True)
    _put(ws, "B1", vd, s, DATE, bold=True, border=True)
    _put(ws, "A2", f"Curve: {res.actual.trade_inputs['market_data'].get('curve')}", s)
    for ref, text in (("A4", "Discount date"), ("B4", "Discount factor"), ("C4", "Zero rate")):
        _put(ws, ref, text, s, bold=True, border=True)
    dates = {}
    for v in (res.actual, res.hypothetical):
        for leg in ("fixed", "floating"):
            for row in _projected(v, leg):
                dates.setdefault(row["payment_date"], row["df"])
    r = 5
    for d in sorted(dates):
        df = dates[d]
        t = (d - vd).days / 365.0
        zero = (-math.log(df) / t * 100.0) if t > 0 and df > 0 else None
        _put(ws, f"A{r}", d, s, DATE, border=True)
        _put(ws, f"B{r}", df, s, "0.00000000", border=True)
        _put(ws, f"C{r}", zero, s, "0.0000", border=True)
        r += 1
    _put(
        ws,
        f"A{r + 1}",
        "Zero rate: continuously compounded, ACT/365F, %, implied by the engine's discount factor.",
        s,
    )


def _notes_sheet(wb, res: HETResult, s: _S) -> None:
    ws = wb.create_sheet("Notes")
    _widths(ws, {"A": 26, "B": 26, "C": 26, "D": 14, "E": 60})
    _put(ws, "A1", "HET run notes (Optima)", s, bold=True)
    rows = [
        ("Optima ID", res.loan.optima_id),
        ("Loan workbook", res.loan.source),
        ("Method selected", res.method),
        ("Tests run", " -> ".join(res.steps_run)),
        ("Designation date", res.designation_date),
        ("Reporting date", res.reporting_date),
    ]
    if res.regression_status:
        rows.append(("Regression Analysis", res.regression_status))
    r = 3
    for label, value in rows:
        _put(ws, f"A{r}", label, s, bold=True)
        _put(ws, f"B{r}", value, s, DATE if isinstance(value, date) else None)
        r += 1
    r += 1
    _put(ws, f"A{r}", "Critical Terms Match", s, bold=True)
    _put(ws, f"B{r}", "PASSED" if res.critical_terms.passed else "FAILED", s, bold=True)
    r += 1
    for c, text in enumerate(["Term", "Loan", "Derivative", "Result", "Note"], start=1):
        cell = ws.cell(r, c, text)
        cell.font, cell.fill, cell.border = s.bold, s.fill, s.border
    for chk in res.critical_terms.checks:
        r += 1
        for c, value in enumerate([chk.term, chk.loan, chk.derivative, chk.status, chk.note], 1):
            cell = ws.cell(r, c, value.strftime("%d-%b-%Y") if isinstance(value, date) else value)
            cell.border = s.border
    r += 2
    _put(ws, f"A{r}", "Rules in use (PROVISIONAL until SME sign-off) and run notes", s, bold=True)
    for note in list(res.notes) + ["Workbook layout: " + d for d in DEVIATIONS]:
        r += 1
        _put(ws, f"A{r}", note, s)


# ── entry point ─────────────────────────────────────────────────────────────────
def write_het_workbook(
    res: HETResult, path, overwrite: bool = False, documentation: Optional[Dict] = None
) -> Path:
    """Write the single HET workbook for one test case (sheets: ``SHEET_ORDER``).

    With ``documentation`` (the hedge documentation's user fields) a "Hedge Summary"
    sheet in the template's layout is added before Notes; it can be loaded back on the
    HET screen."""
    from openpyxl import Workbook

    if res.actual is None or res.hypothetical is None:
        raise ReportError("HET result has no valuations")
    path = _check_new(path, overwrite)
    s = _S()
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_ORDER[0]
    _summary_sheet(ws, res, s)
    _instrument_sheet(wb, "Hedging Instrument", res.actual, res, s)
    for title, key in (
        ("HI + 5%", "actual+5%"),
        ("HI - 5%", "actual-5%"),
        ("Hypo", None),
        ("Hypo+5%", "hypothetical+5%"),
        ("Hypo-5%", "hypothetical-5%"),
    ):
        if key is None:
            _instrument_sheet(wb, title, res.hypothetical, res, s)
        elif key in res.shocked:
            _instrument_sheet(wb, title, res.shocked[key], res, s)
        else:
            _put(
                wb.create_sheet(title),
                "A1",
                f"Not performed: the shocked valuation runs with Dollar Offset (method: "
                f"{res.method}).",
                s,
                bold=True,
            )
    _reset_sheet(wb, res, s)
    _discount_sheet(wb, res, s)
    _regression_sheet(wb, res, s)
    if documentation is not None:
        from services.het.documentation import write_documentation_sheet

        write_documentation_sheet(wb, documentation, res)
    _notes_sheet(wb, res, s)
    wb.save(path)
    return path
