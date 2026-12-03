"""HET Excel reports, written from engine results in the reference layouts.

* ``write_het_report``: "Hedge Testing" sheet of Hedge_Effectiveness_Testing_<date>.xlsx
  (reference: xlsxwriter script) - title, designation date, the three term blocks,
  retrospective and prospective (+5% / -5%) sections, at the reference cell positions and
  formats. A separate "Notes" sheet lists the Critical Terms Match detail and every
  PROVISIONAL rule used; the reference sheet itself is unchanged in layout.
* ``write_irs_valuation_report``: "IRS Valuation" sheet, in the pay-fixed layout
  (Interest_Rate_Swap_Valuation.xlsx) or the receive-fixed layout
  (IRS_ReceiveFixed_PayFloat_Valuation.xlsx), chosen by the swap's fixed-leg side.

Every number comes from the engine (``SwapValuation``/``HETResult``); none of the reference
example values is written. Deviations from the reference scripts, all deliberate:
* HET term blocks: the reference script's headings were swapped relative to their
  contents; here "Loan Terms" heads the loan fields and "Actual Derivative Terms" the swap
  fields (as on the HET screen), at the same positions.
* Currency in labels is the trade currency (the reference mixed "INR" and "USD").
* Counterparty and Bloomberg values are external inputs: their labels are written, the
  values left empty. The pay-fixed reference script had a syntax error at that point.
* Receive-fixed layout: Discount Rate, Discount Factor and Forward Rate use the reference's
  own 4-decimal format (dec_fmt), which the reference defined but did not apply.
* "Discount Rate" is the continuously compounded ACT/365F zero rate implied by the engine's
  discount factor (PROVISIONAL; the reference column did not reproduce its own DFs).
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from services.het.contract import HETResult, OffsetResult, SwapValuation

GREEN = "D9EAD3"
_FREQ_LONG = {
    "Annual": "Annual",
    "Semiannual": "Semi-Annual",
    "Quarterly": "Quarterly",
    "Monthly": "Monthly",
}
_FREQ_SHORT = {"Annual": "A", "Semiannual": "SA", "Quarterly": "Q", "Monthly": "M"}


class ReportError(ValueError):
    pass


# ── shared helpers ──────────────────────────────────────────────────────────────
def _styles():
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    thin = Side(style="thin")
    return {
        "bold": Font(bold=True),
        "title": Font(bold=True, size=14),
        "fill": PatternFill(fill_type="solid", start_color=GREEN, end_color=GREEN),
        "border": Border(left=thin, right=thin, top=thin, bottom=thin),
        "center": Alignment(horizontal="center", vertical="center"),
        "center_wrap": Alignment(horizontal="center", vertical="center", wrap_text=True),
    }


def _d_long(d: date) -> str:  # 24-Jan-2026
    return d.strftime("%d-%b-%Y")


def _d_short(d: date) -> str:  # 24-Jan-26
    return d.strftime("%d-%b-%y")


def _pct_text(value: Optional[float], decimals: int = 2) -> str:
    return "-" if value is None else f"{value:.{decimals}f}%"


def _spread_text(bp: Optional[float], nil: bool) -> str:
    if bp is None:
        return "-"
    if nil and bp == 0:
        return "NIL"
    return f"{bp / 100:.2f}%"


def _index_name(ccy: str, benchmark: str) -> str:
    """'USD SOFR'; a label that already names the currency ('INR OIS') is kept."""
    return benchmark if str(benchmark).upper().startswith(ccy.upper()) else f"{ccy} {benchmark}"


def _check_new(path: Path, overwrite: bool) -> Path:
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        raise ReportError(f"{path}: must be .xlsx")
    if path.exists() and not overwrite:
        raise ReportError(f"{path} exists; not overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# ── HET report ──────────────────────────────────────────────────────────────────
def _outstanding(v: SwapValuation) -> float:
    rows = [r for r in v.priced.cashflows if r.leg == "fixed"]
    return float(rows[0].notional) if rows else 0.0


def _term_blocks(res: HETResult) -> Dict[str, List[tuple]]:
    loan, a, h = res.loan, res.actual, res.hypothetical
    ai, hi = a.trade_inputs, h.trade_inputs
    ccy = ai["trade"]["currency"]
    a_fixed_pay = ai["fixed_leg"]["direction"] == "Pay"
    sched = ai["notional"]["schedule"]
    initial = float(sched[0]["notional"]) if sched else None
    fixed_rate = _pct_text(ai["fixed_leg"]["rate_percent"])
    index = _index_name(ccy, ai["floating_leg"]["benchmark"])
    a_freq = _FREQ_SHORT.get(
        ai["floating_leg"]["payment_frequency"], ai["floating_leg"]["payment_frequency"]
    )
    loan_terms = [
        ("CCY", loan.currency),
        ("Total Amount", loan.notional),
        ("Hedged Amount", loan.hedged_amount),
        ("Effective Date", _d_long(loan.effective_date)),
        ("Maturity", _d_long(loan.maturity_date)),
        ("Rate", loan.coupon_benchmark),
        ("Spread", _spread_text(loan.spread_bp, nil=False)),
        ("Payment Frequency", _FREQ_LONG.get(loan.repayment_frequency, loan.repayment_frequency)),
    ]
    actual_terms = [
        ("CCY", ccy),
        ("Original Notional", initial),
        ("Outstanding Notional", _outstanding(a)),
        ("Effective Date", _d_long(ai["trade"]["effective_date"])),
        ("Maturity", _d_long(ai["trade"]["maturity_date"])),
        ("Pay Fixed Rate" if a_fixed_pay else "Rec Fixed Rate", fixed_rate),
        ("Rec Floating Rate" if a_fixed_pay else "Pay Floating Rate", index),
        ("Spread", _spread_text(ai["floating_leg"]["spread_bp"], nil=True)),
        ("Payment Frequency", a_freq),
    ]
    hypo_terms = [
        ("CCY", ccy),
        ("Hedge Inception Date", _d_long(res.designation_date)),
        ("Notional", initial),
        ("Outstanding Notional", _outstanding(h)),
        ("Effective Date", _d_long(hi["trade"]["effective_date"])),
        ("Maturity", _d_long(hi["trade"]["maturity_date"])),
        ("Rec Fixed Rate" if a_fixed_pay else "Pay Fixed Rate", fixed_rate),
        ("Pay Floating Rate" if a_fixed_pay else "Rec Floating Rate", index),
        ("Spread", _spread_text(hi["floating_leg"]["spread_bp"], nil=True)),
        ("Payment Frequency", a_freq),
    ]
    return {"loan": loan_terms, "actual": actual_terms, "hypo": hypo_terms}


def write_het_report(res: HETResult, path, overwrite: bool = False) -> Path:
    from openpyxl import Workbook

    path = _check_new(path, overwrite)
    s = _styles()
    wb = Workbook()
    ws = wb.active
    ws.title = "Hedge Testing"
    ws.column_dimensions["A"].width = 30
    for col in "BCDFGHJKL":
        ws.column_dimensions[col].width = 20

    def cell(r0, c0, value=None, fmt=None, bold=False, border=False, header=False):
        """0-based row/column, as in the reference (xlsxwriter) script."""
        c = ws.cell(r0 + 1, c0 + 1, value)
        if header:
            c.font, c.fill, c.border, c.alignment = s["bold"], s["fill"], s["border"], s["center"]
        if bold:
            c.font = s["bold"]
        if border:
            c.border = s["border"]
        if fmt:
            c.number_format = fmt
        return c

    def merge_header(r0, c0, r1, c1, text):
        for rr in range(r0, r1 + 1):
            for cc in range(c0, c1 + 1):
                cell(rr, cc, header=True)
        ws.merge_cells(start_row=r0 + 1, start_column=c0 + 1, end_row=r1 + 1, end_column=c1 + 1)
        ws.cell(r0 + 1, c0 + 1).value = text

    def value_cell(r0, c0, value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            cell(r0, c0, value, fmt="#,##0", border=True)
        else:
            cell(r0, c0, value, border=True)

    reporting = res.reporting_date
    ccy = res.actual.trade_inputs["trade"]["currency"]
    ws.merge_cells("A1:L1")
    ws["A1"] = f"Hedge Effectiveness Testing as on {reporting.day} {reporting.strftime('%B %Y')}"
    ws["A1"].font, ws["A1"].alignment = s["title"], s["center"]
    cell(2, 0, "Designation date", bold=True)
    cell(2, 1, _d_long(res.designation_date))

    blocks = _term_blocks(res)
    for c0, c1, title, key in (
        (0, 3, "Loan Terms", "loan"),
        (5, 7, "Actual Derivative Terms", "actual"),
        (9, 11, "Hypothetical Derivative Terms", "hypo"),
    ):
        merge_header(4, c0, 4, c1, title)
        for i, (label, value) in enumerate(blocks[key]):
            cell(6 + i, c0, label, border=True)
            value_cell(6 + i, c0 + 1, value)

    def section(rows, r0):
        for desc, der, hyp in rows:
            cell(r0, 0, desc, border=True)
            cell(r0, 2, der, fmt="#,##0", border=True)
            cell(r0, 5, desc, border=True)
            cell(r0, 7, hyp, fmt="#,##0", border=True)
            r0 += 1
        return r0

    def ratio(r0, offset: OffsetResult):
        cell(r0 + 1, 0, "Hedge Effective Ratio", bold=True)
        if offset.ratio is None:
            cell(r0 + 1, 2, "n/a", border=True)
        else:
            cell(r0 + 1, 2, offset.ratio, fmt="0.00%", border=True)

    if res.retrospective is not None:
        rd = f"{reporting.day} {reporting.strftime('%B %Y')}"
        start = 18
        merge_header(start, 0, start, 11, f"Retrospective Testing as on {rd}")
        cell(start + 2, 1, "Derivative", header=True)
        cell(start + 2, 6, "Hypothetical Derivative", header=True)
        o = res.retrospective
        r = section(
            [
                ("Fair Value as at designation date", o.derivative_start, o.hypothetical_start),
                ("Fair Value as at reporting date", o.derivative_end, o.hypothetical_end),
                (f"Change in Fair Value ({ccy})", o.derivative_change, o.hypothetical_change),
            ],
            start + 4,
        )
        ratio(r, o)

        start = r + 5
        merge_header(start, 0, start, 11, f"Prospective Testing as on {rd}")
        cell(start + 2, 1, "Derivative", header=True)
        cell(start + 2, 6, "Hypothetical Derivative", header=True)
        p = res.prospective["+5%"]
        r = section(
            [
                ("Fair Value at reporting date", p.derivative_start, p.hypothetical_start),
                ("Fair Value shocked by +5%", p.derivative_end, p.hypothetical_end),
                (f"Change in Fair Value ({ccy})", p.derivative_change, p.hypothetical_change),
            ],
            start + 4,
        )
        ratio(r, p)

        start = r + 5
        cell(start, 0, "After Shock - 5%", header=True)
        m = res.prospective["-5%"]
        r = section(
            [
                ("Fair Value at reporting date", m.derivative_start, m.hypothetical_start),
                ("Fair Value shocked by -5%", m.derivative_end, m.hypothetical_end),
                (f"Change in Fair Value ({ccy})", m.derivative_change, m.hypothetical_change),
            ],
            start + 2,
        )
        ratio(r, m)

    _notes_sheet(wb, res, s)
    wb.save(path)
    return path


def _notes_sheet(wb, res: HETResult, s) -> None:
    ws = wb.create_sheet("Notes")
    ws.column_dimensions["A"].width = 24
    for col in "BCDE":
        ws.column_dimensions[col].width = 26
    ws["A1"] = "HET run notes"
    ws["A1"].font = s["title"]
    rows = [
        ("Optima ID", res.loan.optima_id),
        ("Loan workbook", res.loan.source),
        ("Method selected", res.method),
        ("Tests run", " → ".join(res.steps_run)),
        ("Designation date", _d_long(res.designation_date)),
        ("Reporting date", _d_long(res.reporting_date)),
    ]
    if res.regression_status:
        rows.append(("Regression Analysis", res.regression_status))
    r = 3
    for label, value in rows:
        ws.cell(r, 1, label).font = s["bold"]
        ws.cell(r, 2, value)
        r += 1
    r += 1
    ws.cell(r, 1, "Critical Terms Match").font = s["bold"]
    ws.cell(r, 2, "PASSED" if res.critical_terms.passed else "FAILED")
    r += 1
    for c, h in enumerate(["Term", "Loan", "Derivative", "Result", "Note"], start=1):
        x = ws.cell(r, c, h)
        x.font, x.fill, x.border, x.alignment = s["bold"], s["fill"], s["border"], s["center"]
    for chk in res.critical_terms.checks:
        r += 1
        for c, v in enumerate(
            [chk.term, _fmt(chk.loan), _fmt(chk.derivative), chk.status, chk.note], start=1
        ):
            ws.cell(r, c, v).border = s["border"]
    r += 2
    ws.cell(r, 1, "Notes and provisional rules").font = s["bold"]
    for note in res.notes:
        r += 1
        ws.cell(r, 1, note)


def _fmt(v: Any) -> Any:
    if isinstance(v, date):
        return _d_long(v)
    return v


# ── IRS valuation reports ───────────────────────────────────────────────────────
def _aligned_rows(v: SwapValuation) -> List[Dict[str, Any]]:
    """One row per payment date with the fixed and floating projected rows."""
    from services.irs_outputs.excel_report import _leg_rows

    fixed = [r for r in _leg_rows(v.priced, "fixed") if r["status"] == "Projected"]
    floating = [r for r in _leg_rows(v.priced, "floating") if r["status"] == "Projected"]
    if [r["payment_date"] for r in fixed] != [r["payment_date"] for r in floating]:
        raise ReportError(
            f"{v.label}: the legs do not pay on the same dates; the reference "
            "valuation layout needs one row per common payment date"
        )
    vd = v.priced.valuation_date
    out = []
    for f, g in zip(fixed, floating):
        t = (f["payment_date"] - vd).days / 365.0
        zero = (-math.log(f["df"]) / t * 100.0) if t > 0 and f["df"] > 0 else None
        out.append({"fixed": f, "floating": g, "zero": zero})
    return out


def _swap_terms(v: SwapValuation):
    ti = v.trade_inputs
    return ti, ti["trade"], ti["fixed_leg"], ti["floating_leg"], ti["notional"]["schedule"]


def write_irs_valuation_report(v: SwapValuation, path, overwrite: bool = False) -> Path:
    if v.pay_leg == "fixed":
        return _write_pay_fixed(v, _check_new(path, overwrite))
    return _write_receive_fixed(v, _check_new(path, overwrite))


def _write_pay_fixed(v: SwapValuation, path: Path) -> Path:
    """Layout of Interest_Rate_Swap_Valuation.xlsx (pay fixed, receive floating)."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    s = _styles()
    wb = Workbook()
    ws = wb.active
    ws.title = "IRS Valuation"
    for col in range(1, 20):
        ws.column_dimensions[get_column_letter(col)].width = 18
    ws.merge_cells("A1:F1")
    ws["A1"], ws["A1"].font = "Contract", s["title"]
    ws["A3"], ws["A3"].font = "Interest Rate Swap", s["bold"]

    summary = [
        ("PV of Pay Leg", v.pv_pay),
        ("PV of Receive Leg", v.pv_receive),
        ("Net Present Value - MTM", v.npv),
        ("Accrued - Pay", v.accrued_pay),
        ("Accrued - Receive", v.accrued_receive),
        ("Net Accrued", v.net_accrued),
        ("Clean MTM", v.clean),
    ]
    for r, (label, value) in enumerate(summary, start=5):
        a, b = ws.cell(r, 1, label), ws.cell(r, 2, value)
        a.font, a.border, b.border, b.number_format = s["bold"], s["border"], s["border"], "#,##0"

    ti, trade, fx, fl, sched = _swap_terms(v)
    rows = _aligned_rows(v)
    initial = float(sched[0]["notional"]) if sched else None
    terms = [
        ("Principal (Pay)", initial),
        ("Currency", trade["currency"]),
        ("PAY DCC", fx["day_count"]),
        ("Pay Rate (%)", fx["rate_percent"]),
        ("Pay Frequency", _FREQ_LONG.get(fx["payment_frequency"], fx["payment_frequency"])),
        ("Principal (Receive)", initial),
        ("Receive Index", fl["benchmark"]),
        ("Receive Frequency", _FREQ_LONG.get(fl["payment_frequency"], fl["payment_frequency"])),
        ("Effective Date", _d_short(trade["effective_date"])),
        ("Maturity Date", _d_short(trade["maturity_date"])),
        ("Pricing Date", _d_short(trade["valuation_date"])),
        ("First Coupon Date", _d_short(sched[0]["payment_date"]) if sched else None),
    ]
    for r, (label, value) in enumerate(terms, start=15):
        ws.cell(r, 1, label).font = s["bold"]
        ws.cell(r, 2, value)

    start = 32
    headers = [
        "Payment Date",
        "Start Date",
        "End Date",
        "Principal Repayment",
        "Outstanding Principal",
        "Interest Payment",
        "Interest + Principal",
        "Discount Rate",
        "Discount Factor",
        "Discounted CF",
        "Reset Date",
        "Forward Rate",
        "Principal Repayment",
        "Outstanding Principal",
        "Interest Received",
        "Interest + Principal",
        "Discounted CF",
    ]
    for c, h in enumerate(headers, start=1):
        x = ws.cell(start, c, h)
        x.font, x.fill, x.border, x.alignment = s["bold"], s["fill"], s["border"], s["center"]
    r = start + 1
    for row in rows:
        f, g = row["fixed"], row["floating"]
        values = [
            _d_short(f["payment_date"]),
            _d_short(f["accrual_start"]),
            _d_short(f["accrual_end"]),
            f["amortisation"],
            f["notional"],
            f["amount"],
            f["amount"],
            row["zero"],
            f["df"],
            f["pv"],
            _d_short(g["accrual_start"]),
            g["rate"] * 100.0,
            g["amortisation"],
            g["notional"],
            g["amount"],
            g["amount"],
            g["pv"],
        ]
        for c, value in enumerate(values, start=1):
            x = ws.cell(r, c, value)
            x.border = s["border"]
            if isinstance(value, (int, float)):
                x.number_format = "#,##0.0000"
        r += 1

    tot = r + 3
    ws.cell(tot, 1, "PV of Pay Leg")
    ws.cell(tot, 2, v.pv_pay)
    ws.cell(tot + 2, 1, "PV of Receive Leg")
    ws.cell(tot + 2, 2, v.pv_receive)
    ws.cell(tot + 4, 1, "Net Present Value")
    ws.cell(tot + 4, 2, f"=B{tot}+B{tot + 2}")
    for rr in (tot, tot + 2, tot + 4):
        ws.cell(rr, 1).font = s["bold"]
        ws.cell(rr, 2).border = s["border"]
        ws.cell(rr, 2).number_format = "#,##0"
    comp = tot + 8
    ws.cell(comp, 1, "Cpty Value")  # external input: value not supplied
    ws.cell(comp + 2, 1, "BBG Value")  # external input: value not supplied
    ws.freeze_panes = "A33"
    wb.save(path)
    return path


def _write_receive_fixed(v: SwapValuation, path: Path) -> Path:
    """Layout of IRS_ReceiveFixed_PayFloat_Valuation.xlsx (receive fixed, pay floating)."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    s = _styles()
    num_fmt = "#,##0;(#,##0)"
    dec_fmt = "#,##0.0000"
    wb = Workbook()
    ws = wb.active
    ws.title = "IRS Valuation"
    for col in range(1, 18):
        ws.column_dimensions[get_column_letter(col)].width = 18
    ws.merge_cells("A1:G1")
    ws["A1"], ws["A1"].font = "Contract", s["title"]
    ws["A3"], ws["A3"].font = "Interest Rate Swap", s["bold"]

    summary = [
        ("PV of Rec Leg", v.pv_receive),
        ("PV of Pay Leg", v.pv_pay),
        ("Net Present Value - MTM", v.npv),
        ("Rec Accrued", v.accrued_receive),
        ("Pay Accrued", v.accrued_pay),
        ("Net Accrued", v.net_accrued),
        ("Clean MTM", v.clean),
    ]
    for r, (label, value) in enumerate(summary, start=5):
        a, b = ws.cell(r, 1, label), ws.cell(r, 2, value)
        a.font, a.border, b.border, b.number_format = s["bold"], s["border"], s["border"], num_fmt

    ti, trade, fx, fl, sched = _swap_terms(v)
    rows = _aligned_rows(v)
    initial = float(sched[0]["notional"]) if sched else None
    ccy = trade["currency"]
    terms = [
        ("Principal (Pay)", initial),
        ("Currency", ccy),
        ("PAY DCC", fl["day_count"]),
        ("Drawdown Rate", "-"),
        ("Principal (Rec)", initial),
        ("Currency", ccy),
        ("REC DCC", fx["day_count"]),
        ("Rec Fixed Rate %", fx["rate_percent"]),
        ("Pay Index", _index_name(ccy, fl["benchmark"])),
        ("Pay Frequency", _FREQ_LONG.get(fl["payment_frequency"], fl["payment_frequency"])),
        ("Rec Frequency", _FREQ_LONG.get(fx["payment_frequency"], fx["payment_frequency"])),
        ("Effective Date", _d_short(trade["effective_date"])),
        ("End Date", _d_short(trade["maturity_date"])),
        ("Pricing Date", _d_short(trade["valuation_date"])),
        ("Effective Date", _d_short(trade["effective_date"])),
    ]
    for r, (label, value) in enumerate(terms, start=15):
        ws.cell(r, 1, label).font = s["bold"]
        ws.cell(r, 2, value)

    start = 35
    ws.merge_cells(start_row=start, start_column=1, end_row=start, end_column=17)
    t = ws.cell(start, 1, "Interest Rate Swap")
    t.font, t.alignment = s["title"], s["center_wrap"]
    ws.merge_cells(start_row=start + 2, start_column=1, end_row=start + 2, end_column=10)
    ws.merge_cells(start_row=start + 2, start_column=11, end_row=start + 2, end_column=17)
    ws.cell(start + 2, 1, "Rec FIX Side")
    ws.cell(start + 2, 11, "Pay FLOAT Side")
    headers = [
        "Payment Date",
        "Start Date",
        "End Date",
        "Principal Repayment",
        "Outstanding Principal",
        "Interest Received",
        "Interest & Principal",
        "Discount Rate",
        "Discount Factor",
        "Discounted CF",
        "Reset Date",
        "Forward Rate",
        "Principal Repayment",
        "Outstanding Principal",
        "Interest Payment",
        "Interest & Principal",
        "Discounted CF",
    ]
    header_row = start + 4
    for c, h in enumerate(headers, start=1):
        x = ws.cell(header_row, c, h)
        x.font, x.fill, x.border, x.alignment = s["bold"], s["fill"], s["border"], s["center_wrap"]
    r = header_row + 1
    for row in rows:
        f, g = row["fixed"], row["floating"]
        values = [
            _d_short(f["payment_date"]),
            _d_short(f["accrual_start"]),
            _d_short(f["accrual_end"]),
            f["amortisation"],
            f["notional"],
            f["amount"],
            f["amount"],
            row["zero"],
            f["df"],
            f["pv"],
            _d_short(g["accrual_start"]),
            g["rate"] * 100.0,
            g["amortisation"],
            g["notional"],
            g["amount"],
            g["amount"],
            g["pv"],
        ]
        for c, value in enumerate(values, start=1):
            x = ws.cell(r, c, value)
            x.border = s["border"]
            if isinstance(value, (int, float)):
                # rates and discount factors: the reference's own dec_fmt (it defined it but
                # applied num_fmt, which shows every discount factor as "1")
                x.number_format = dec_fmt if c in (8, 9, 12) else num_fmt
        r += 1

    pv_row = r + 5
    for label, value in (
        ("PV of Rec Leg", v.pv_receive),
        ("PV of Pay Leg", v.pv_pay),
        ("Net Present Value", v.npv),
    ):
        ws.cell(pv_row, 1, label).font = s["bold"]
        ws.cell(pv_row, 2, value).number_format = num_fmt
        pv_row += 3
    ws.cell(pv_row + 2, 1, "Cpty Value").font = s["bold"]  # external input: value not supplied
    ws.freeze_panes = "A40"
    ws.sheet_view.showGridLines = True
    wb.save(path)
    return path
