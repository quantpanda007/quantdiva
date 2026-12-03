"""HET phase 1: loan inputs, method sequence, Critical Terms Match, valuation through the
existing IRS engine, dollar offset, prospective shocks and the Excel reports."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

from services.het.contract import METHODS, HETInputError, OffsetResult
from services.het.engine import run_het
from services.het.loan_inputs import read_loan_details, read_method_rules
from services.het.valuation import hypothetical_inputs
from services.het.workbook import SHEET_ORDER, ReportError, write_het_workbook

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "examples" / "het"
TC4 = EXAMPLES / "Loan_Details_TC004_SLLSL9RX.xlsx"  # USD SOFR, seasoned, no accrual
TC8 = EXAMPLES / "Loan_Details_TC008_SLLSL9S6.xlsx"  # INR IRSWOF, accrued interest
BASELINES = ROOT / "tests" / "fixtures" / "irs_expected_outputs"


def _baseline(case):
    return json.loads((BASELINES / f"{case}.json").read_text())["expected"]


def _edit(src: Path, dst: Path, **changes) -> Path:
    """Copy a loan workbook, replacing values (column B) by label."""
    wb = load_workbook(src)
    ws = wb["Loan Details"]
    for row in ws.iter_rows(min_col=1, max_col=2):
        label = str(row[0].value or "").strip()
        if label in changes:
            row[1].value = changes[label]
    wb.save(dst)
    return dst


@pytest.fixture(scope="module")
def tc8_full():
    return run_het(TC8, "Regression Analysis")


# ── loan workbook ──────────────────────────────────────────────────────────────
def test_loan_details_are_read_by_label():
    loan = read_loan_details(TC8)
    assert loan.optima_id == "SLLSL9S6" and loan.currency == "INR"
    assert (
        loan.notional == 4_500_000 and loan.drawdown_rate == 1 and loan.hedged_amount == 4_500_000
    )
    assert loan.effective_date == date(2026, 2, 28) and loan.maturity_date == date(2027, 3, 31)
    assert loan.spread_bp == pytest.approx(50.0)  # 0.50% cell -> 50 bp
    assert loan.repayment_frequency == "Semiannual"  # "Repaymant" label accepted
    assert loan.drawdown_frequency is None and loan.stub_start_date is None  # "None" -> None


def test_spread_as_plain_number_is_basis_points(tmp_path):
    wb = load_workbook(TC4)
    ws = wb["Loan Details"]
    cell = next(r[1] for r in ws.iter_rows(min_col=1, max_col=2) if r[0].value == "Spread")
    cell.value, cell.number_format = 30, "General"
    wb.save(tmp_path / "x.xlsx")
    assert read_loan_details(tmp_path / "x.xlsx").spread_bp == 30
    assert read_loan_details(
        _edit(TC4, tmp_path / "y.xlsx", Spread="0.30%")
    ).spread_bp == pytest.approx(30)


def test_missing_required_value_and_missing_label_are_reported(tmp_path):
    path = _edit(TC4, tmp_path / "x.xlsx", Currency=None, Notional="abc")
    with pytest.raises(HETInputError) as e:
        read_loan_details(path)
    text = "\n".join(e.value.issues)
    assert "currency: required" in text and "is not a number" in text
    wb = load_workbook(TC4)
    wb["Loan Details"]["A4"].value = "Something else"  # Currency label removed
    wb.save(tmp_path / "y.xlsx")
    with pytest.raises(HETInputError, match="labels not found"):
        read_loan_details(tmp_path / "y.xlsx")


# ── method rules ───────────────────────────────────────────────────────────────
def test_method_rules_sheet_matches_the_implemented_sequence():
    assert read_method_rules(TC4) == METHODS
    assert METHODS["Dollar Offset"] == ("Critical Terms Match", "Dollar Offset")


def test_a_different_method_rule_is_rejected(tmp_path):
    wb = load_workbook(TC4)
    wb["Method Rules"]["B3"].value = "Dollar Offset"  # drops Critical Terms Match
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(HETInputError, match="differs from the implemented sequence"):
        read_method_rules(tmp_path / "x.xlsx")


@pytest.mark.parametrize(
    "method,steps",
    [
        ("Critical Terms Match", ["Critical Terms Match"]),
        ("Dollar Offset", ["Critical Terms Match", "Dollar Offset"]),
        ("Regression Analysis", ["Critical Terms Match", "Dollar Offset", "Regression Analysis"]),
    ],
)
def test_only_the_required_steps_run(method, steps):
    res = run_het(TC4, method)
    assert res.steps_run == steps
    assert (res.retrospective is not None) == ("Dollar Offset" in steps)
    assert bool(res.prospective) == ("Dollar Offset" in steps)
    assert (res.regression_status is not None) == ("Regression Analysis" in steps)


def test_regression_on_simulated_scenarios(tc8_full):
    from services.het.regression import SCENARIOS

    reg = tc8_full.regression
    assert len(SCENARIOS) == 16 and 0.0 not in SCENARIOS
    assert [p.shock for p in reg.points] == list(SCENARIOS)
    p = next(p for p in reg.points if p.shock == 0.05)  # same as the +5% prospective test
    assert p.derivative_change == pytest.approx(tc8_full.prospective["+5%"].derivative_change)
    assert p.hypothetical_change == pytest.approx(tc8_full.prospective["+5%"].hypothetical_change)
    assert reg.slope == pytest.approx(-1.0) and reg.r_squared == pytest.approx(1.0)
    assert reg.passed and tc8_full.regression_status.startswith("PASSED")


def test_regression_fails_when_the_hedge_is_oversized(tmp_path):
    # hedged amount half the swap notional: the swap moves twice as much as the hypo
    res = run_het(_edit(TC8, tmp_path / "x.xlsx", **{"Drawdown Rate": 0.5}), "Regression Analysis")
    reg = res.regression
    assert reg.slope == pytest.approx(-2.0, rel=1e-6) and reg.r_squared == pytest.approx(1.0)
    assert not reg.passed
    assert [ok for _, _, ok in reg.checks] == [True, False, True]
    assert res.regression_status.startswith("FAILED")


def test_matching_loan_passes_critical_terms(tc8_full):
    ctm = tc8_full.critical_terms
    assert ctm.passed
    statuses = {c.term: c.status for c in ctm.checks}
    assert statuses["Arrear/Advance"] == "Not compared"  # term-rate swap: no timing
    assert all(s == "Match" for t, s in statuses.items() if t != "Arrear/Advance")


def test_mismatched_terms_fail_and_dollar_offset_still_runs(tmp_path):
    path = _edit(TC4, tmp_path / "x.xlsx", **{"Notional": 900000, "Spread": 45})
    res = run_het(path, "Dollar Offset")
    assert not res.critical_terms.passed
    bad = {c.term for c in res.critical_terms.checks if c.status == "Mismatch"}
    assert bad == {"Hedged Amount", "Spread (bp)"}
    assert res.retrospective is not None
    assert res.hypothetical.trade_inputs["trade"]["notional"] == pytest.approx(900000)


def test_loan_dates_off_the_swap_schedule_stop_the_run(tmp_path):
    path = _edit(TC4, tmp_path / "x.xlsx", **{"Maturity Date": date(2027, 3, 31)})
    with pytest.raises(HETInputError, match="loan's own amortisation schedule"):
        run_het(path, "Dollar Offset")


def test_unknown_optima_id_is_reported(tmp_path):
    with pytest.raises(HETInputError, match="no IRS trade with Trade ID"):
        run_het(_edit(TC4, tmp_path / "x.xlsx", **{"Optima ID": "NOPE"}), "Critical Terms Match")


# ── valuation through the IRS engine ───────────────────────────────────────────
@pytest.mark.parametrize("loan,case", [(TC4, "TC4"), (TC8, "TC8")])
def test_actual_derivative_is_the_approved_engine_valuation(loan, case):
    res = run_het(loan, "Critical Terms Match")
    expected = _baseline(case)
    assert res.actual.npv == pytest.approx(expected["npv"], abs=1e-6)
    assert res.actual.priced.fixed_leg_npv == pytest.approx(expected["fixed_leg_npv"], abs=1e-6)
    assert res.actual.priced.floating_leg_npv == pytest.approx(
        expected["floating_leg_npv"], abs=1e-6
    )


def test_hypothetical_is_built_from_the_loan_terms(tc8_full):
    a, h = tc8_full.actual, tc8_full.hypothetical
    assert h.pay_leg == "floating" and a.pay_leg == "fixed"
    hi = h.trade_inputs
    assert hi["fixed_leg"]["direction"] == "Receive"
    assert hi["floating_leg"]["direction"] == "Pay"
    assert hi["floating_leg"]["spread_bp"] == 0  # SME sample: Hypo spread NIL
    assert hi["fixed_leg"]["rate_percent"] == a.trade_inputs["fixed_leg"]["rate_percent"]
    assert hi["trade"]["effective_date"] == tc8_full.loan.effective_date
    assert hi["notional"]["schedule"][0]["notional"] == pytest.approx(tc8_full.loan.hedged_amount)
    # same fixed leg, opposite side; floating leg without the spread
    assert h.priced.fixed_leg_npv == pytest.approx(-a.priced.fixed_leg_npv, abs=1e-6)
    assert a.trade_inputs["fixed_leg"]["direction"] == "Pay"  # actual inputs untouched


def test_hypothetical_notional_is_the_hedged_amount(tmp_path):
    path = _edit(TC8, tmp_path / "x.xlsx", **{"Drawdown Rate": 0.5})
    res = run_het(path, "Critical Terms Match")
    sched = res.hypothetical.trade_inputs["notional"]["schedule"]
    assert [r["notional"] for r in sched] == pytest.approx([2250000, 1500000, 750000])


def test_hypothetical_needs_the_loan_schedule_when_dates_differ(tc8_full):
    from dataclasses import replace

    loan = replace(tc8_full.loan, maturity_date=date(2027, 6, 30))
    with pytest.raises(HETInputError, match="amortisation schedule"):
        hypothetical_inputs(tc8_full.actual.trade_inputs, loan)


def test_accrued_and_clean_values(tc8_full):
    a = tc8_full.actual
    # fixed leg: 4.5m x 10% x 31/365 (28-Feb to 31-Mar, ACT/365), paid
    assert a.accrued_pay == pytest.approx(-4_500_000 * 0.10 * 31 / 365, abs=1e-6)
    period1 = next(r for r in a.priced.cashflows if r.leg == "floating" and r.period == 1)
    assert a.accrued_receive == pytest.approx(4_500_000 * period1.rate * 31 / 365, abs=1e-6)
    assert a.clean == pytest.approx(a.npv - a.accrued_pay - a.accrued_receive, abs=1e-9)


def test_shock_scales_projected_index_rates_only(tc8_full):
    base, up = tc8_full.actual, tc8_full.shocked["actual+5%"]
    assert up.pv_pay == pytest.approx(base.pv_pay, abs=1e-9)  # fixed leg unchanged
    expected = sum(
        r.present_value * (((r.rate - r.spread) * 1.05 + r.spread) / r.rate)
        for r in base.priced.cashflows
        if r.leg == "floating"
    )
    assert up.pv_receive == pytest.approx(expected, abs=1e-6)
    down = tc8_full.shocked["actual-5%"]
    assert up.clean - base.clean == pytest.approx(base.clean - down.clean, abs=1e-6)


# ── dollar offset ──────────────────────────────────────────────────────────────
def test_dollar_offset_ratio_reproduces_the_reference_example():
    # Hedge_Effectiveness_Testing_31Mar2026 reference figures
    assert OffsetResult("retro", 0, 40377, 0, -40377).ratio == pytest.approx(1.0)
    assert OffsetResult("+5%", 40377, 59904, -40377, -59904).ratio == pytest.approx(1.0)
    assert OffsetResult("x", 0, 90, 0, -100).ratio == pytest.approx(0.9)
    assert OffsetResult("x", 0, 90, 0, 0).ratio is None


def test_retrospective_and_prospective_use_clean_values(tc8_full):
    r = tc8_full.retrospective
    assert r.derivative_end == pytest.approx(tc8_full.actual.clean)
    assert r.hypothetical_end == pytest.approx(tc8_full.hypothetical.clean)
    assert r.ratio == pytest.approx(abs(r.derivative_change / r.hypothetical_change))
    p = tc8_full.prospective["+5%"]
    assert p.derivative_end == pytest.approx(tc8_full.shocked["actual+5%"].clean)


# ── reports ────────────────────────────────────────────────────────────────────
REFERENCE_EXAMPLE_VALUES = {40377, -40377, 44253, 59904, 20850, 19527, 386468, 430721, 210965}


def _all_values(ws):
    return [c.value for row in ws.iter_rows() for c in row if c.value is not None]


def test_one_workbook_with_the_sme_sheets(tc8_full, tmp_path):
    wb = load_workbook(write_het_workbook(tc8_full, tmp_path / "het.xlsx"))
    assert wb.sheetnames == SHEET_ORDER
    assert SHEET_ORDER[:10] == [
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
    ]
    notes = "\n".join(str(v) for v in _all_values(wb["Notes"]))
    assert "PROVISIONAL" in notes and "Critical Terms Match" in notes
    for name in SHEET_ORDER[:9]:
        assert not REFERENCE_EXAMPLE_VALUES & {
            round(v) for v in _all_values(wb[name]) if isinstance(v, float)
        }


def test_summary_sheet_layout(tc8_full, tmp_path):
    ws = load_workbook(write_het_workbook(tc8_full, tmp_path / "het.xlsx"))[
        "Hedge Effectiveness Summary"
    ]
    merged = {str(m) for m in ws.merged_cells.ranges}
    assert {"A1:D1", "A6:B6", "D4:E4", "G4:H4", "G6:H6", "A17:I18", "A26:I27"} <= merged
    assert ws["A1"].value == "Hedge Effectiveness Testing as on 31 March 2026"
    assert ws["B2"].value.date() == date(2026, 2, 28) and ws["B2"].number_format == "d-mmm-yy"
    assert (ws["A6"].value, ws["D4"].value, ws["G6"].value) == (
        "Loan Terms",
        "Actual Derivative Terms",
        "Hypo Derivative Terms",
    )
    assert ws["A6"].fill.start_color.rgb.endswith("002060")
    assert ws["B9"].value == pytest.approx(4500000) and ws["H15"].value == "NIL"
    r, p, m = tc8_full.retrospective, tc8_full.prospective["+5%"], tc8_full.prospective["-5%"]
    assert ws["E22"].value == pytest.approx(tc8_full.actual.clean)
    assert ws["H22"].value == pytest.approx(tc8_full.hypothetical.clean)
    assert ws["E24"].value == pytest.approx(r.derivative_change)
    assert ws["B22"].value == pytest.approx(r.ratio) and ws["B22"].number_format == "0%"
    assert ws["E31"].value == pytest.approx(p.derivative_end)
    assert ws["B31"].value == pytest.approx(p.ratio) and ws["B36"].value == pytest.approx(m.ratio)
    assert ws["H38"].value == pytest.approx(m.hypothetical_change)


def test_hedging_instrument_sheet_has_the_amortisation_schedule(tc8_full, tmp_path):
    ws = load_workbook(write_het_workbook(tc8_full, tmp_path / "het.xlsx"))["Hedging Instrument"]
    a = tc8_full.actual
    assert ws["I2"].value == "PV of Pay Leg" and ws["J2"].value == pytest.approx(-a.pv_pay)
    assert ws["J4"].value == pytest.approx(a.npv) and ws["J6"].value == pytest.approx(a.clean)
    assert ws["M6"].value == pytest.approx(a.net_accrued)
    assert (ws["D13"].value, ws["K13"].value) == ("PAY FIX Side", "REC FLOAT Side")
    assert ws["A14"].value == "Payment Date" and ws["L14"].value == "Forward Rate"
    rows = range(15, 18)  # TC8: three remaining periods
    assert [ws.cell(r, 5).value for r in rows] == [4500000, 3000000, 1500000]
    assert [ws.cell(r, 4).value for r in rows] == [1500000, 1500000, 1500000]
    assert sum(ws.cell(r, 10).value for r in rows) == pytest.approx(-a.pv_pay)
    assert sum(ws.cell(r, 17).value for r in rows) == pytest.approx(a.pv_receive)
    assert ws["J19"].value == pytest.approx(-a.pv_pay)
    assert ws["A22"].value == "Net Present Value " and ws["B22"].value == pytest.approx(a.npv)
    assert ws["A23"].value == "Cpty Value" and ws["A24"].value == "BBG Value"


def test_shocked_and_hypo_sheets(tc8_full, tmp_path):
    wb = load_workbook(write_het_workbook(tc8_full, tmp_path / "het.xlsx"))
    up = wb["HI + 5%"]
    s = tc8_full.shocked["actual+5%"]
    assert up["L14"].value == "Forward Rate*1.05" and up["I4"].value == pytest.approx(s.npv)
    assert up["L15"].value == pytest.approx(
        wb["Hedging Instrument"]["L15"].value * 1.05 - 0.5 * 0.05
    )  # index rate scaled, 50 bp spread kept
    assert wb["HI - 5%"]["L14"].value == "Forward Rate*0.95"
    hypo = wb["Hypo"]
    assert (hypo["D13"].value, hypo["J13"].value) == ("Rec FIX Side", "Pay FLOAT Side")
    assert hypo["H2"].value == "PV of Rec Leg"
    assert hypo["I6"].value == pytest.approx(tc8_full.hypothetical.clean)
    assert wb["Hypo-5%"]["I4"].value == pytest.approx(tc8_full.shocked["hypothetical-5%"].npv)


def test_regression_sheet_and_summary_block(tc8_full, tmp_path):
    wb = load_workbook(write_het_workbook(tc8_full, tmp_path / "het.xlsx"))
    ws = wb["Regression"]
    reg = tc8_full.regression
    assert "Regression Analysis" in ws["A1"].value and "TC008" in ws["A1"].value
    assert ws["A5"].value == "HEDGE EFFECTIVE"
    assert [ws[f"C{r}"].value for r in (6, 7, 8)] == ["Slope (b)", "R-squared", "Slope p-value"]
    assert ws["E6"].value == pytest.approx(reg.slope) and ws["E7"].value == pytest.approx(1.0)
    assert [ws[f"F{r}"].value for r in (6, 7, 8)] == ["PASS"] * 3
    assert ws["B10"].value == "y = 0.00 - 1.0000 x"
    assert ws["A17"].value == "Observations" and ws["B17"].value == 16
    assert ws["C15"].value == "Slope (b)" and ws["D15"].value == pytest.approx(reg.slope)
    assert [ws.cell(r, 2).value for r in range(22, 38)] == [p.shock for p in reg.points]
    assert ws["E22"].value == pytest.approx(reg.fitted(reg.points[0].hypothetical_change))
    assert len(ws._charts) == 1 and len(ws._charts[0].series) == 2
    text = "\n".join(str(v) for v in _all_values(ws))
    assert "simulated scenarios" in text and "R-squared >= 0.80" in text
    summary = wb["Hedge Effectiveness Summary"]
    assert summary["A43"].value == "Result" and summary["B43"].value == "PASSED"
    assert summary["B45"].value == pytest.approx(reg.slope)


def test_regression_sheet_shows_a_failure(tmp_path):
    res = run_het(_edit(TC8, tmp_path / "x.xlsx", **{"Drawdown Rate": 0.5}), "Regression Analysis")
    ws = load_workbook(write_het_workbook(res, tmp_path / "het.xlsx"))["Regression"]
    assert ws["A5"].value == "NOT EFFECTIVE"
    assert [ws[f"F{r}"].value for r in (6, 7, 8)] == ["FAIL", "PASS", "PASS"]
    assert ws["F6"].fill.start_color.rgb.endswith("FFC7CE")


def test_regression_statistics(tc8_full):
    reg = tc8_full.regression
    assert reg.n == 16 and reg.multiple_r == pytest.approx(1.0)
    assert reg.adjusted_r_squared == pytest.approx(1.0)
    names = [row[0] for row in reg.coefficient_table()]
    assert names == ["Intercept (a)", "Slope (b)"]


def test_market_data_sheets(tc8_full, tmp_path):
    wb = load_workbook(write_het_workbook(tc8_full, tmp_path / "het.xlsx"))
    resets = wb["Reset rates"]
    assert resets["A4"].value == "Reset date" and resets["A5"].value.date() == date(2026, 2, 27)
    assert resets["B5"].value == pytest.approx(5.36)  # 5.86% period rate less 50 bp spread
    dfs = wb["Discount factor"]
    assert [dfs.cell(r, 1).value.date() for r in range(5, 8)] == [
        date(2026, 8, 31),
        date(2027, 2, 26),
        date(2027, 3, 31),
    ]
    assert dfs["B5"].value == pytest.approx(wb["Hedging Instrument"]["I15"].value)
    assert "FIMMDA Spreads" not in wb.sheetnames


def test_critical_terms_only_workbook(tmp_path):
    res = run_het(TC4, "Critical Terms Match")
    wb = load_workbook(write_het_workbook(res, tmp_path / "het.xlsx"))
    assert wb.sheetnames == SHEET_ORDER
    assert "Not performed" in wb["Hedge Effectiveness Summary"]["B21"].value
    assert "Not performed" in wb["HI + 5%"]["A1"].value
    assert wb["Hedging Instrument"]["J4"].value == pytest.approx(res.actual.npv)
    assert "daily compounded" in wb["Reset rates"]["A5"].value


def test_workbook_is_not_overwritten(tc8_full, tmp_path):
    path = write_het_workbook(tc8_full, tmp_path / "het.xlsx")
    with pytest.raises(ReportError):
        write_het_workbook(tc8_full, path)


def test_command_line_writes_one_workbook_per_test_case(tmp_path):
    from scripts.run_het import main

    assert (
        main(["--loan", str(TC8), "--method", "Dollar Offset", "--output-dir", str(tmp_path)]) == 0
    )
    assert [p.name for p in tmp_path.iterdir()] == ["HET_TC008_SLLSL9S6_2026-03-31.xlsx"]
