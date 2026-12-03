"""Build example Loan Details workbooks for HET from IRS test cases.

    python -m scripts.build_het_example_loans [--sheets TC004 TC008] [--out examples/het]

Each example describes a loan whose terms equal the floating leg of the named IRS test
case (a perfectly matched hedge), in the layout of the Loan Details template: labels in
column A, values in column B, plus the Method Rules sheet. They are demonstration inputs,
not client data; existing files are not replaced unless --overwrite is given.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.het.contract import METHODS  # noqa: E402
from services.irs_inputs.excel_reader import read_trade_sheet  # noqa: E402

IRS_WORKBOOK = ROOT / "examples" / "irs" / "Optima_IRS_Test_Case_Inputs_v4.xlsx"
LABELS = [
    "Optima ID",
    "Transaction ID",
    "Currency",
    "Notional",
    "Drawdown Rate",
    "Start date",
    "Effective Date",
    "Maturity Date",
    "Coupon Benchmark",
    "Spread",
    "Repaymant Frequency",
    "Drawdown Frequency",
    "Day Count convention",
    "Arrear/Advance",
    "Stub Start date",
    "Stub End date",
]


def build(sheet: str, out_dir: Path, overwrite: bool = False) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    t = read_trade_sheet(IRS_WORKBOOK, sheet)
    trade, fl = t["trade"], t["floating_leg"]
    path = out_dir / f"Loan_Details_{sheet}_{trade['trade_id']}.xlsx"
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} exists (use --overwrite)")
    values = [
        trade["trade_id"],
        f"LOAN-{trade['trade_id']}",
        trade["currency"],
        t["notional"]["schedule"][0]["notional"],
        1,
        trade["effective_date"],
        trade["effective_date"],
        trade["maturity_date"],
        (
            fl["benchmark"]
            if fl["benchmark"].upper().startswith(trade["currency"].upper())
            else f"{trade['currency']} {fl['benchmark']}"
        ),
        (fl["spread_bp"] or 0) / 10000.0,
        fl["payment_frequency"],
        "None",
        fl["day_count"],
        "Arrear" if fl["index_tenor"] == "1D" else "Advance",
        "None",
        "None",
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "Loan Details"
    ws["B1"] = "Loan Details"
    ws["B1"].font = Font(bold=True)
    for i, (label, value) in enumerate(zip(LABELS, values), start=2):
        ws.cell(i, 1, label)
        cell = ws.cell(i, 2, value)
        if label == "Spread":
            cell.number_format = "0.00%"
        elif label in ("Start date", "Effective Date", "Maturity Date"):
            cell.number_format = "dd-mmm-yyyy"
        elif label == "Notional":
            cell.number_format = "#,##0.00"
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 24
    rules = wb.create_sheet("Method Rules")
    rules["A1"], rules["B1"] = "User selection", "Backend operations"
    rules["A1"].font = rules["B1"].font = Font(bold=True)
    for r, (name, ops) in enumerate(METHODS.items(), start=2):
        rules.cell(r, 1, name)
        rules.cell(r, 2, " → ".join(ops))
    rules.column_dimensions["A"].width = 24
    rules.column_dimensions["B"].width = 70
    out_dir.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Build example Loan Details workbooks for HET.")
    p.add_argument("--sheets", nargs="+", default=["TC004", "TC008"])
    p.add_argument("--out", default=str(ROOT / "examples" / "het"))
    p.add_argument("--overwrite", action="store_true")
    a = p.parse_args(argv)
    for sheet in a.sheets:
        print(build(sheet, Path(a.out), a.overwrite))
    return 0


if __name__ == "__main__":
    sys.exit(main())
