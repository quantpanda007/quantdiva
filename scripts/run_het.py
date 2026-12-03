"""Run Hedge Effectiveness Testing for one loan and write the Excel reports.

    python -m scripts.run_het --loan examples/het/Loan_Details_TC004_SLLSL9RX.xlsx
                              --method "Dollar Offset"
                              [--irs-workbook examples/irs/Optima_IRS_Test_Case_Inputs_v4.xlsx]
                              [--designation-date YYYY-MM-DD] [--output-dir results/het]
                              [--documentation Hedge_Summary.xlsx] [--pdf]
                              [--overwrite]

The loan's Optima ID selects the IRS test case (same Trade ID) in the IRS input workbook;
the actual and hypothetical derivatives are priced by the existing IRS engine. Methods:
"Critical Terms Match", "Dollar Offset", "Regression Analysis" (cumulative).

Writes ONE workbook per test case, in the SME sample's sheet layout:
  <output-dir>/HET_<test case>_<Optima ID>_<reporting date>.xlsx
  (Hedge Effectiveness Summary, Hedging Instrument, HI +/-5%, Hypo, Hypo +/-5%,
   Reset rates, Discount factor, Notes)

--documentation: a workbook with a "Hedge Summary" sheet (the hedge documentation
template); it is added to the HET workbook. --pdf also writes the PDF report
(HET_<test case>_<Optima ID>_<reporting date>.pdf), with the template's default wording
where no documentation is given.

Exit codes: 0 done; 2 input problem (all listed); 1 pricing or report error.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import price_irs_engine as engine  # noqa: E402
from core.exceptions.errors import PricingError  # noqa: E402
from services.het.contract import METHODS, HETInputError  # noqa: E402
from services.het.documentation import read_documentation_workbook  # noqa: E402
from services.het.engine import DEFAULT_IRS_WORKBOOK, run_het  # noqa: E402
from services.het.pdf_report import ReportError as PdfReportError  # noqa: E402
from services.het.pdf_report import write_het_pdf  # noqa: E402
from services.het.workbook import ReportError, write_het_workbook  # noqa: E402
from services.irs_inputs.contract import InputValidationError  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Hedge Effectiveness Testing (phase 1).")
    p.add_argument("--loan", required=True, help="Loan Details workbook (.xlsx)")
    p.add_argument("--method", required=True, choices=list(METHODS))
    p.add_argument("--irs-workbook", default=str(DEFAULT_IRS_WORKBOOK))
    p.add_argument("--designation-date", default=None, help="YYYY-MM-DD (default: loan Start date)")
    p.add_argument("--output-dir", default=str(ROOT / "results" / "het"))
    p.add_argument("--documentation", default=None, help="workbook with a Hedge Summary sheet")
    p.add_argument("--pdf", action="store_true", help="also write the PDF report")
    p.add_argument("--overwrite", action="store_true")
    a = p.parse_args(argv)
    try:
        designation = date.fromisoformat(a.designation_date) if a.designation_date else None
        res = run_het(a.loan, a.method, a.irs_workbook, designation)
        documentation = read_documentation_workbook(a.documentation) if a.documentation else None
    except (
        HETInputError,
        InputValidationError,
        engine.MarketDataResolutionError,
        ValueError,
    ) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except PricingError as exc:
        print(f"PRICING ERROR: {exc}", file=sys.stderr)
        return 1

    name = f"HET_{res.test_case}_{res.loan.optima_id}_{res.reporting_date.isoformat()}.xlsx"
    try:
        files = [write_het_workbook(res, Path(a.output_dir) / name, a.overwrite, documentation)]
        if a.pdf:
            files.append(
                write_het_pdf(
                    res,
                    documentation,
                    Path(a.output_dir) / name.replace(".xlsx", ".pdf"),
                    a.overwrite,
                )
            )
    except (ReportError, PdfReportError) as exc:
        print(f"REPORT ERROR: {exc}", file=sys.stderr)
        return 1

    ccy = res.actual.trade_inputs["trade"]["currency"]
    print(
        f"HET {res.loan.optima_id}  method: {res.method}  tests run: {' -> '.join(res.steps_run)}"
    )
    print(f"Designation {res.designation_date}  reporting {res.reporting_date}")
    print(f"Critical Terms Match: {'PASSED' if res.critical_terms.passed else 'FAILED'}")
    for c in res.critical_terms.checks:
        print(f"  {c.term:<18} loan={c.loan!s:<22} derivative={c.derivative!s:<22} {c.status}")
    for v in (res.actual, res.hypothetical):
        print(
            f"{v.label:<12} NPV {v.npv:>16,.2f}  accrued {v.net_accrued:>14,.2f}  "
            f"clean {v.clean:>16,.2f} {ccy}"
        )
    if res.retrospective:
        for name, o in [("Retrospective", res.retrospective)] + [
            (f"Prospective {k}", o) for k, o in res.prospective.items()
        ]:
            ratio = "n/a" if o.ratio is None else f"{o.ratio:.2%}"
            print(
                f"{name:<16} change derivative {o.derivative_change:>14,.2f}  "
                f"hypothetical {o.hypothetical_change:>14,.2f}  ratio {ratio}"
            )
    if res.regression_status:
        print(f"Regression Analysis: {res.regression_status}")
    print("Provisional rules in use are listed on the workbook's Notes sheet.")
    print("\nFiles:")
    for f in files:
        print(f"  {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
