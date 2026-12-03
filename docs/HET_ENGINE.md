# Hedge Effectiveness Testing (HET), phase 1: engine and Excel workbook

Core engine only: no frontend or API changes. Derivative valuation is the existing IRS engine.

```
python -m scripts.run_het --loan examples/het/Loan_Details_TC004_SLLSL9RX.xlsx --method "Dollar Offset"
```

Options:

| Option | Meaning |
|---|---|
| `--method` | `"Critical Terms Match"`, `"Dollar Offset"` or `"Regression Analysis"` |
| `--irs-workbook` | Default `examples/irs/Optima_IRS_Test_Case_Inputs_v4.xlsx` |
| `--designation-date YYYY-MM-DD` | Default: the loan's Start date |
| `--output-dir` | Default `results/het` |
| `--overwrite` | Replace an existing workbook |

Exit codes: 0 done; 2 input problem (all listed); 1 pricing or report error.

## Flow

| Step | Module | Does |
|---|---|---|
| Loan inputs | `services/het/loan_inputs.py` | **Loan Details sheet:** labels in column A, values in column B, found by label. Empty or "None" is `None`. A %-formatted spread is converted to bp; a plain number is read as bp. **Method Rules sheet:** must equal the implemented sequence, otherwise it is an error. |
| Method | `services/het/contract.py` `METHODS` | Critical Terms Match → + Dollar Offset → + Regression Analysis (cumulative). Only the steps the selected method requires run. |
| Actual derivative | `services/het/valuation.py` | The IRS input sheet whose Trade ID equals the loan's **Optima ID**, read with `excel_reader` and priced with `normalize` → `price_normalized`, the same as the command line and the IRS screen. |
| Hypothetical derivative | `valuation.py` | Built from the loan terms on the actual swap's conventions (see the provisional rules), priced the same way. |
| Critical Terms Match | `services/het/critical_terms.py` | Loan terms against the actual swap, term by term. |
| Dollar offset | `services/het/engine.py` | **Retrospective:** designation → reporting date. **Prospective:** +5% and −5%. Both on clean values. |
| Regression | `services/het/regression.py` | Simple simulated-scenario regression (assumptions below). |
| Workbook | `services/het/workbook.py` | One workbook per test case, in the SME sample's layout (below). |

Output: **one workbook per test case**, `<output-dir>/HET_<test case>_<Optima ID>_<reporting date>.xlsx`, for example `results/het/HET_TC008_SLLSL9S6_2026-03-31.xlsx`. Its sheets follow the SME sample workbook's order, labels, cell positions, merges and number formats:

| Sheet | Contents |
|---|---|
| Hedge Effectiveness Summary | Loan Terms, Actual Derivative Terms and Hypo Derivative Terms; retrospective dollar offset (ratio B22); prospective +5% (B31) and −5% (B36) |
| Hedging Instrument | The actual swap: header terms, PV / NPV / Accrued / Clean MTM, the Pay/Rec/Net accrual block, then the amortisation schedule. Pay FIX side: principal repayment, outstanding principal, interest, interest + principal, discount rate, DF, discounted CF. Rec FLOAT side: reset date, forward rate, and the same columns. Totals, PV / NPV block, Cpty / BBG labels. |
| HI + 5%, HI − 5% | Same layout, shocked ("Forward Rate*1.05" / "*0.95") |
| Hypo, Hypo+5%, Hypo−5% | The hypothetical derivative: "Rec FIX Side" / "Pay FLOAT Side" |
| Reset rates | Index fixings already set on the valuation date |
| Discount factor | Payment date, DF and zero rate from the engine's curve |
| Regression | Optima addition. Overall verdict (HEDGE EFFECTIVE / NOT EFFECTIVE) and an acceptance scorecard (slope, R², p-value, with PASS/FAIL in green/red). Then the fitted line, regression statistics (multiple R, R², adjusted R², standard error, observations) and a coefficients table (coefficient, standard error, t stat, p-value, 95% bounds). Then the 16 scenario observations with fitted values and residuals, a scatter chart with the fitted line, and the assumptions. The summary sheet shows the result from row 40. |
| Notes | Optima addition: run details, the CTM table, every provisional rule and the layout deviations |

With "Critical Terms Match" only, the dollar-offset cells and the shocked sheets say "Not performed".

Example loans: `python -m scripts.build_het_example_loans` builds `examples/het/Loan_Details_TC004_SLLSL9RX.xlsx` (USD SOFR) and `..._TC008_SLLSL9S6.xlsx` (INR IRSWOF, with accrued interest). These are loans matching the swap's floating leg, for demonstration.

## HET screen, API and PDF report

**Screen.** Open it from the HET tile on the Optima home page. The page is `page-het` in `frontend/static/optima.html`, with behaviour in `frontend/static/modules/het.js` and styles in `frontend/static/css/het.css`. It has five tabs:

1. **Loan & Test Setup:**
   - the loan fields, editable, with "Load from workbook";
   - the IRS test case matched by Optima ID (read only), with the default IRS input workbook or an uploaded one;
   - method and designation date;
   - **Run**. The Excel workbook downloads automatically after each run.
2. **Hedge Documentation:** the "Hedge Designation and Assessment Summary", items 1–18 of the SME template.
   - Fields marked *auto* come from the loan, the swap and the run. The others are typed by the user and start from the template's wording.
   - "Load from workbook" reads a "Hedge Summary" sheet.
   - Buttons: **Download Excel** and **Download PDF report**.
3. **Results:**
   - verdict cards and the terms compared;
   - sub-tabs for Critical Terms Match, Dollar Offset (with gauges against 80–125%), Regression (scorecard, statistics, coefficients, scenarios, chart) and Valuations.
4. **Schedules:** the six views of the Excel workbook (Hedging Instrument, HI ±5%, Hypo, Hypo ±5%), plus reset rates and discount factors.
5. **Notes:** the run's notes and provisional rules.

The page computes nothing. Every number comes from the API.

**API** (`api/v1/endpoints/het.py`, under `/api/v1/het`):

| Endpoint | What it does |
|---|---|
| `GET /options` | Methods, loan field choices, documentation field definitions |
| `POST /loan-workbook` | Reads the loan fields from a Loan Details workbook |
| `POST /documentation-workbook` | Reads the documentation fields from a "Hedge Summary" sheet |
| `GET /irs-trade?optima_id=` | Returns the matched IRS test case |
| `POST /run` | Runs `run_het_for_loan` and returns the results as JSON (`services/het/serialize.py`) |
| `POST /report` | Returns the HET workbook, plus a "Hedge Summary" sheet when documentation is sent |
| `POST /report/pdf` | Returns the PDF report |

The run and report requests are multipart: `payload` (JSON with `loan`, `method`, `designation_date` and `documentation`) and an optional `irs_workbook` file.

**Hedge documentation** (`services/het/documentation.py`) holds the template's items and wording, the auto fields, and the reading and writing of the "Hedge Summary" sheet. The template's placeholders (`dd-mm-yyyy`, `XXX`, `Pay/Receive` …) are never treated as values.

**PDF report** (`services/het/pdf_report.py`, fpdf2, A4):
- **Part A:** the hedge documentation, items 1–14, in the template's table.
- **Part B:** the results:
  - verdict strip and conclusion;
  - B1 Critical Terms Match;
  - B2 Dollar Offset;
  - B3 Regression, with a chart;
  - B4 the basis of the results (provisional rules).
- **Part C:** sign-off, items 15–18, with a box to sign.

The conclusion reads "highly effective" when every test run passes. Otherwise it names the tests that did not.

The PDF needs the `fpdf2` package (`pip install fpdf2`), which Optima's FX report also uses.

**Command line:** `--documentation <workbook with a Hedge Summary sheet>` adds the sheet to the workbook, and `--pdf` also writes the PDF report.

## Provisional rules (pending SME confirmation)

Each is stated in the code, on the workbook's Notes sheet and in `HETResult.notes`.

| Rule | Provisional treatment | Evidence |
|---|---|---|
| Accrued / clean | Accrued = notional × period rate × day count fraction from accrual start to reporting date (the leg's day count); the floating leg uses the period's projected rate. Clean = NPV − net accrued. | Reference: 36,300 and 40,176 reproduce exactly |
| Fair values used | Clean values | Reference retrospective uses Clean MTM 40,377 |
| ±5% shock | Projected floating index rates × (1 ± 5%); spread, fixed leg and discount factors unchanged; floating accrued scaled the same way; includes the current period even when its rate is already fixed | Reference +5% screen: receive PV and accrued × 1.05 exactly; 59,904 and 20,850 reproduce |
| Hypothetical derivative | Built from the loan terms. Notional = hedged amount, with the swap's amortisation profile scaled to it. Effective date, maturity, payment frequency and day count come from the loan. Legs are opposite to the actual swap. Fixed rate = the actual swap's fixed rate. Floating spread **NIL**. Calendar, business day, fixing and compounding conventions are the swap's. If the swap has an amortisation schedule and the loan's dates or frequency differ from it, the run stops: the loan's own amortisation schedule is needed. | SME sample workbook: the Hypo terms are linked to the Loan Terms; Hypo Spread = "NIL". Chosen with the user, 3 Dec 2026. (The earlier reference scripts showed a pure mirror, FV = −actual.) |
| Designation | Date = loan Start date unless given; fair values at designation = 0 | No designation-date market data |
| Hedge effective ratio | abs(Δ derivative / Δ hypothetical) | Reference 40,377 / 40,377 = 100% |
| Effectiveness range | The Notes sheet and console show the ratio against 80%-125%; the reference report shows the ratio only | – |
| Critical Terms Match | Currency, hedged amount (notional × drawdown rate) against the swap's initial notional, effective date, maturity date, floating benchmark, spread (bp), payment frequency; day count and arrear/advance when the loan states a usable value. Exact match. A failed CTM does not stop Dollar Offset. | The term blocks of the reference report |
| Discount Rate column | Continuously compounded ACT/365F zero rate implied by the engine's discount factor | The reference column did not reproduce its own DFs |

## Regression Analysis: assumptions (PROVISIONAL)

A simple framework, built on stated assumptions because the SME has not given a method. The assumptions are in `services/het/regression.py` and are repeated on the Regression and Notes sheets.

1. **Data:** Optima has one market data snapshot (the reporting date), so there is no history to regress on. The observations are **simulated scenarios** on that snapshot.
2. **Scenarios:** the same mechanism as the ±5% prospective test. The projected floating index rates of both swaps are scaled by (1 + s), for s from −20% to +20% in 2.5% steps, excluding 0. That gives 16 observations. Spreads, fixed legs and discount factors are unchanged, and nothing is repriced beyond the engine's own cashflow rows.
3. **Variables:** x = change in the hypothetical's clean fair value; y = change in the actual derivative's clean fair value. Both are measured from the reporting-date clean value.
4. **Model:** ordinary least squares with intercept, y = a + b·x (`scipy.stats.linregress`).
5. **Acceptance:** all three must hold. R² ≥ 0.80; slope between −1.25 and −0.80; slope p-value < 0.05.
6. **Not computable** if x does not vary.

**What it can and cannot detect.** Both floating legs are driven by the same index scaling, so the points lie on a straight line and R² is about 1 by construction. What the test effectively checks is the slope, i.e. the size of the hedge against the hedged item. A hedged amount of half the swap notional gives slope −2 and fails. Basis, timing and curve-shape risk would only show with historical data or curve-shift scenarios. Those are left for the SME's method.

## Deviations from the SME sample workbook

- **Values, not formulas:** every number is an engine result, written as a value. The sample links cells with formulas.
- **Schedules:** only the periods still to be paid on the valuation date are listed; settled periods are left out. The legs must pay on the same dates; otherwise it is an error.
- **Principal Repayment:** the principal repaid on the row's payment date, i.e. this period's outstanding minus the next period's; the last row repays the rest.
- **Signs:** interest, discounted cash flows and leg PVs are shown as positive amounts; NPV = PV receive − PV pay (= the engine NPV). Discounted Cash Flows (Interest) = interest × DF (no principal exchange).
- **Discount Rate / Zero rate:** continuously compounded ACT/365F rate implied by the engine's DF.
- **Reset Date:** from the trade's reset schedule. Daily-compounded legs (SOFR) show "Compounded".
- **Cell B7** of the instrument sheets holds the floating spread in %. In the sample it is an unlabelled number.
- **Shocked sheets:** column totals stay under the discounted CF columns (J, Q). The sample put them in I and P.
- **Cpty Value / BBG Value:** labels only; the values are external inputs.
- **Summary:** the dollar-offset changes and ratios are the engine's (ratio = abs(Δ derivative / Δ hypothetical)).

## Open items for the SME

1. **Schedules and conventions** for loans that are not taken from an IRS test case: business day convention and calendar (the reference dates are unadjusted), stubs, Day Count ("Rule to be set up").
2. **SOFR timing** (arrear vs advance) and the fixings for periods started before the reporting date.
3. **Fair value at designation:** value it on designation-date market data, or zero at inception?
4. **Loan valuation:** is the hypothetical derivative the hedged item's measure, or is a separate loan valuation needed (curve, conventions)?
5. **Critical Terms Match criteria and tolerances.** Does a CTM pass alone conclude a CTM-only test?
6. **Dollar offset:** formula, sign and pass range.
7. **Shock definition:** relative ±5% on forwards (as evidenced) or a curve shift? Index only, or index plus spread?
8. **Regression Analysis:** the simple framework below is a placeholder until the SME confirms the method: historical or simulated data, variables (changes or levels), observation frequency and history, minimum observations, acceptance criteria and report layout.
9. **Drawdown Rate and Drawdown Frequency** meaning. Hedged amount = notional × drawdown rate is provisional.
10. **Counterparty and Bloomberg comparison values:** source.
11. **FIMMDA spreads:** the sample's hidden FIMMDA sheet is not used by the test and is not produced (confirmed by the user).
12. **Hypothetical derivative:** is its fixed rate the swap's fixed rate, or the par rate at designation (so that FV at designation = 0)? When the loan's dates or frequency differ from an amortising swap, the loan's own amortisation schedule is needed.

## Tests

`tests/unit/test_het/test_het_engine.py` (34 tests) and `test_het_frontend.py` (16 tests) cover:
- loan and Method Rules parsing and validation;
- the cumulative sequence (only the required steps run);
- CTM pass and fail. Dollar Offset still runs after a CTM fail; the run stops when the loan's dates are off the swap's schedule.
- actual swap = the approved TC4/TC8 baselines;
- hypothetical built from the loan (opposite legs, spread NIL, hedged-amount notional);
- accrued, clean and the shock;
- dollar-offset ratios;
- regression: the scenarios, a perfect fit that passes, and an oversized hedge (slope −2) that fails;
- the workbook:
  - sheet order;
  - summary cells and merges;
  - the amortisation schedule and its totals;
  - shocked and Hypo sheets;
  - Reset rates and Discount factor (no FIMMDA sheet);
  - the Regression sheet and the summary regression block;
  - the CTM-only workbook;
  - no overwrite;
  - no SME example values written;
- the command line (one workbook per test case);
- the screen's loan fields (same results as the workbook);
- the hedge documentation:
  - the template's placeholders;
  - the round trip through the "Hedge Summary" sheet;
  - validation;
  - auto values;
- the PDF report (full run, and CTM only);
- every API endpoint, including errors and an uploaded IRS workbook;
- the page's markup and script contract.
