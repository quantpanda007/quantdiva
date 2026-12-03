"""HET PDF report: the hedge documentation (Part A), the effectiveness results (Part B)
and the sign-off (Part C), on A4. Layout as agreed in the HET screen mockup.

Every number comes from the ``HETResult``; the documentation rows come from
``documentation.report_rows`` (the same rows as the Excel "Hedge Summary" sheet).
Uses fpdf2 with its core fonts only (text is reduced to Latin-1), and only long-standing
calls (cell, rect, line, ellipse), so it works across fpdf2 versions.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.het import documentation as docs
from services.het.contract import HETResult
from services.het.engine import EFFECTIVE_RANGE

NAVY = (20, 59, 92)
ACCENT = (40, 124, 177)
TEXT = (22, 59, 92)
MUTED = (62, 113, 148)
LINE = (183, 216, 234)
GOOD = (46, 107, 87)
GOOD_BG = (230, 242, 236)
BAD = (160, 68, 85)
BAD_BG = (250, 232, 235)
LIGHT = (243, 249, 253)

PAGE_W, PAGE_H, MARGIN, BOTTOM = 210.0, 297.0, 15.0, 282.0
WIDTH = PAGE_W - 2 * MARGIN
FONT, SIZE, LH, PAD = "Helvetica", 8.0, 3.7, 1.2

_REPLACE = {
    "−": "-",
    "–": "-",
    "—": "-",
    "→": "->",
    "·": "|",
    "≥": ">=",
    "≤": "<=",
    "±": "+/-",
    "×": "x",
    "Δ": "chg ",
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
    "…": "...",
    "✓": "",
    "₹": "Rs.",
    " ": " ",
}


SIGNOFF_FROM = 15  # items 15-18 (prepared by, reviewed by, date, signature)


class ReportError(ValueError):
    pass


def _s(text: Any) -> str:
    out = "" if text is None else str(text)
    for k, v in _REPLACE.items():
        out = out.replace(k, v)
    return out.encode("latin-1", "replace").decode("latin-1")


def _d(value: Optional[date]) -> str:
    return value.strftime("%d-%m-%Y") if value else ""


def _n(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return "n/a"
    text = f"{abs(value):,.{digits}f}"
    return f"({text})" if value < 0 and round(abs(value), digits) != 0 else text


def _term(value: Any) -> str:
    """A critical-terms value: dates dd-mm-yyyy, whole numbers without decimals."""
    if value is None:
        return ""
    if isinstance(value, date):
        return _d(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.4g}"
    return str(value)


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value:.2%}"


class _Report:
    def __init__(self, res: HETResult):
        from fpdf import FPDF

        self.res = res
        self.pdf = FPDF(orientation="P", unit="mm", format="A4")
        self.pdf.set_auto_page_break(False)
        self.pdf.set_margins(MARGIN, MARGIN, MARGIN)
        self.pdf.alias_nb_pages()
        self.y = MARGIN
        self.ref = (
            f"{res.loan.optima_id} | {res.test_case} | {res.reporting_date.strftime('%d-%b-%Y')}"
        )

    # ── primitives ──
    def font(self, size=SIZE, bold=False, color=TEXT):
        self.pdf.set_font(FONT, "B" if bold else "", size)
        self.pdf.set_text_color(*color)

    def wrap(self, text: str, width: float) -> List[str]:
        """Lines of ``text`` that fit ``width`` mm in the current font."""
        lines: List[str] = []
        for para in _s(text).split("\n"):
            words, line = para.split(" "), ""
            for word in words:
                trial = f"{line} {word}".strip() if line else word
                if self.pdf.get_string_width(trial) <= width or not line:
                    line = trial
                else:
                    lines.append(line)
                    line = word
            lines.append(line)
        return lines

    def text(self, x, y, w, text, align="L", size=SIZE, bold=False, color=TEXT) -> float:
        """Wrapped text at (x, y); returns its height."""
        self.font(size, bold, color)
        lines = self.wrap(text, w - 2 * PAD)
        lh = LH * size / SIZE
        for i, line in enumerate(lines):
            self.pdf.set_xy(x + PAD, y + PAD + i * lh)
            self.pdf.cell(w - 2 * PAD, lh, line, align=align)
        return len(lines) * lh + 2 * PAD

    def height(self, text, w, size=SIZE, bold=False) -> float:
        self.font(size, bold)
        return len(self.wrap(text, w - 2 * PAD)) * LH * size / SIZE + 2 * PAD

    def box(self, x, y, w, h, fill=None, border=LINE):
        if fill:
            self.pdf.set_fill_color(*fill)
        self.pdf.set_draw_color(*border)
        self.pdf.set_line_width(0.2)
        self.pdf.rect(x, y, w, h, "FD" if fill else "D")

    def need(self, h: float):
        if self.y + h > BOTTOM:
            self.new_page()

    # ── page furniture ──
    def new_page(self, first=False):
        p = self.pdf
        p.add_page()
        self.font(7, True, ACCENT)
        p.set_xy(MARGIN, MARGIN)
        p.cell(
            WIDTH / 2, 4, "OPTIMA  |  HEDGE EFFECTIVENESS TESTING" if first else docs.TITLE.upper()
        )
        self.font(7.5, False, MUTED)
        p.set_xy(MARGIN + WIDTH / 2, MARGIN)
        p.cell(WIDTH / 2, 4, _s(self.ref), align="R")
        y = MARGIN + 5
        if first:
            self.font(15, True, TEXT)
            p.set_xy(MARGIN, y)
            p.cell(WIDTH, 8, docs.TITLE)
            y += 9
        p.set_draw_color(*NAVY)
        p.set_line_width(0.8)
        p.line(MARGIN, y, PAGE_W - MARGIN, y)
        p.set_line_width(0.2)
        # footer
        p.set_draw_color(*LINE)
        p.line(MARGIN, BOTTOM + 3, PAGE_W - MARGIN, BOTTOM + 3)
        self.font(6.5, False, MUTED)
        p.set_xy(MARGIN, BOTTOM + 4)
        p.cell(
            WIDTH * 0.8,
            4,
            _s(
                f"Generated by Optima on {date.today().strftime('%d-%b-%Y')} | HET engine; "
                "results rest on the provisional rules listed in B4"
            ),
        )
        p.set_xy(MARGIN + WIDTH * 0.8, BOTTOM + 4)
        p.cell(WIDTH * 0.2, 4, f"Page {p.page_no()} of {{nb}}", align="R")
        self.y = y + 4

    def heading(self, text, size=9.5, color=NAVY, gap=2.5):
        self.need(12)
        self.y += gap
        self.font(size, True, color)
        self.pdf.set_xy(MARGIN, self.y)
        self.pdf.cell(WIDTH, 5, _s(text))
        self.y += 6

    def paragraph(self, text, size=SIZE, color=TEXT, bold=False):
        h = self.height(text, WIDTH, size, bold)
        self.need(h)
        self.text(MARGIN, self.y, WIDTH, text, size=size, color=color, bold=bold)
        self.y += h

    def table(
        self,
        header: Sequence[str],
        rows: List[Sequence[Any]],
        widths: Sequence[float],
        aligns: Optional[Sequence[str]] = None,
        colors: Optional[List[Sequence[Optional[Tuple]]]] = None,
        bold_rows: Sequence[int] = (),
    ):
        """A table that wraps cells and breaks across pages (header repeated)."""
        aligns = aligns or ["L"] * len(widths)

        def draw_header():
            h = max(self.height(t, w, 7.5, True) for t, w in zip(header, widths))
            x = MARGIN
            for t, w, a in zip(header, widths, aligns):
                self.box(x, self.y, w, h, fill=NAVY, border=NAVY)
                self.text(x, self.y, w, t, a, 7.5, True, (255, 255, 255))
                x += w
            self.y += h

        self.need(14)
        draw_header()
        for r, row in enumerate(rows):
            bold = r in bold_rows
            cells = [_s(c) for c in row]
            h = max(self.height(t, w, SIZE, bold) for t, w in zip(cells, widths))
            if self.y + h > BOTTOM:
                self.new_page()
                draw_header()
            x = MARGIN
            for c, (t, w, a) in enumerate(zip(cells, widths, aligns)):
                color = colors[r][c] if colors and colors[r][c] else None
                fill = LIGHT if bold else None
                if color:
                    fill = GOOD_BG if color == GOOD else BAD_BG if color == BAD else fill
                self.box(x, self.y, w, h, fill=fill)
                self.text(x, self.y, w, t, a, SIZE, bold or bool(color), color or TEXT)
                x += w
            self.y += h
        self.y += 2

    # ── Part A ──
    def documentation(self, groups):
        """Documentation rows (``documentation.report_rows`` groups) as the template's
        Sl No. / Particulars / sub-particular / Description table."""
        widths = (10.0, 48.0, 44.0, WIDTH - 102.0)
        header = ("Sl No.", "Particulars", "", "Description")

        def draw_header():
            x = MARGIN
            for t, w in zip(header, widths):
                self.box(x, self.y, w, 6, fill=NAVY, border=NAVY)
                self.text(x, self.y, w, t, "L", 7.5, True, (255, 255, 255))
                x += w
            self.y += 6

        draw_header()
        for no, particular, items in groups:
            single = len(items) == 1 and items[0][0] is None
            if single:
                text = items[0][1]
                h = max(
                    self.height(particular, widths[1] + widths[2], SIZE, True),
                    self.height(text, widths[3]),
                )
                if self.y + h > BOTTOM:
                    self.new_page()
                    draw_header()
                x = MARGIN
                self.box(x, self.y, widths[0], h)
                self.text(x, self.y, widths[0], str(no), "C", SIZE, True, ACCENT)
                x += widths[0]
                self.box(x, self.y, widths[1] + widths[2], h)
                self.text(x, self.y, widths[1] + widths[2], particular, "L", SIZE, True)
                x += widths[1] + widths[2]
                self.box(x, self.y, widths[3], h)
                self.text(x, self.y, widths[3], text)
                self.y += h
                continue
            heights = [
                max(self.height(lbl or "", widths[2]), self.height(txt, widths[3]))
                for lbl, txt in items
            ]
            total = max(sum(heights), self.height(particular, widths[1], SIZE, True))
            heights[-1] += total - sum(heights)
            if self.y + total > BOTTOM:
                self.new_page()
                draw_header()
            self.box(MARGIN, self.y, widths[0], total)
            self.text(MARGIN, self.y, widths[0], str(no), "C", SIZE, True, ACCENT)
            self.box(MARGIN + widths[0], self.y, widths[1], total)
            self.text(MARGIN + widths[0], self.y, widths[1], particular, "L", SIZE, True)
            y = self.y
            for (lbl, txt), h in zip(items, heights):
                x = MARGIN + widths[0] + widths[1]
                self.box(x, y, widths[2], h)
                self.text(x, y, widths[2], lbl or "", color=MUTED)
                self.box(x + widths[2], y, widths[3], h)
                self.text(x + widths[2], y, widths[3], txt)
                y += h
            self.y = y

    def signoff(self, groups):
        widths = (10.0, 92.0, WIDTH - 102.0)
        for no, particular, items in groups:
            text = items[0][1]
            h = max(self.height(particular, widths[1], SIZE, True), self.height(text, widths[2]))
            if no == 18:
                h = max(h, 16.0)  # room to sign
            self.need(h)
            x = MARGIN
            for w, t, kw in (
                (widths[0], str(no), {"align": "C", "bold": True, "color": ACCENT}),
                (widths[1], particular, {"bold": True}),
                (widths[2], text, {}),
            ):
                self.box(x, self.y, w, h)
                self.text(x, self.y, w, t, **kw)
                x += w
            self.y += h

    # ── Part B ──
    def verdicts(self) -> List[Tuple[str, str, Optional[bool]]]:
        res = self.res
        out = [
            (
                "Critical terms",
                "PASSED" if res.critical_terms.passed else "FAILED",
                res.critical_terms.passed,
            )
        ]
        lo, hi = EFFECTIVE_RANGE

        def ok(r):
            return None if r is None else lo <= r <= hi

        if res.retrospective:
            out.append(
                ("Retrospective DO", _pct(res.retrospective.ratio), ok(res.retrospective.ratio))
            )
            for k, o in res.prospective.items():
                out.append((f"Prospective {k}", _pct(o.ratio), ok(o.ratio)))
        if res.regression is not None:
            reg = res.regression
            out.append(
                (
                    "Regression",
                    "PASSED"
                    if reg.passed
                    else ("NOT COMPUTABLE" if reg.passed is None else "FAILED"),
                    reg.passed,
                )
            )
        return out

    def results(self):
        res = self.res
        self.heading(f"Part B | Hedge effectiveness results as on {_d(res.reporting_date)}")
        verdicts = self.verdicts()
        self.need(16)
        w = WIDTH / len(verdicts)
        for i, (name, value, ok) in enumerate(verdicts):
            x = MARGIN + i * w
            fill, color = (GOOD_BG, GOOD) if ok else (BAD_BG, BAD)
            self.box(x + 0.6, self.y, w - 1.2, 13, fill=fill, border=color)
            self.text(x + 0.6, self.y, w - 1.2, name.upper(), "L", 6.5, True, color)
            self.text(x + 0.6, self.y + 5, w - 1.2, value, "L", 10, True, color)
        self.y += 15
        failed = [n for n, _, ok in verdicts if ok is not True]
        lo, hi = EFFECTIVE_RANGE
        conclusion = (
            f"Conclusion: the hedging relationship is highly effective as on "
            f"{_d(res.reporting_date)}; every test run passed."
            if not failed
            else f"Conclusion: the hedging relationship is NOT effective as on "
            f"{_d(res.reporting_date)}: {', '.join(failed)} did not pass."
        )
        self.paragraph(conclusion, 8.5, GOOD if not failed else BAD, True)
        self.paragraph(
            f"Method selected: {res.method} ({' -> '.join(res.steps_run)}). Effectiveness "
            f"range {lo:.0%}-{hi:.0%}. Designation date {_d(res.designation_date)}. "
            f"Hedging instrument: IRS test case {res.test_case}.",
            8,
            MUTED,
        )

        self.heading("B1 | Critical terms match", 8.5, ACCENT)
        rows, colors = [], []
        for c in res.critical_terms.checks:
            loan, der = _term(c.loan), _term(c.derivative)
            color = GOOD if c.status == "Match" else BAD if c.status == "Mismatch" else None
            rows.append([c.term, loan, der, c.status, c.note or ""])
            colors.append([None, None, None, color, None])
        self.table(
            ("Term", "Loan", "Derivative", "Result", "Note"),
            rows,
            (34, 32, 32, 24, WIDTH - 122),
            colors=colors,
        )

        if res.retrospective:
            ccy = res.actual.trade_inputs["trade"]["currency"]
            self.heading(f"B2 | Dollar offset ({ccy}, clean fair values)", 8.5, ACCENT)
            rows, colors, bold = [], [], []
            tests = [
                (
                    "Retrospective",
                    res.retrospective,
                    f"Designation {_d(res.designation_date)}",
                    f"Reporting {_d(res.reporting_date)}",
                )
            ]
            tests += [
                (f"Prospective {k}", o, "Reporting date", f"Shocked by {k}")
                for k, o in res.prospective.items()
            ]
            for name, o, start, end in tests:
                ok = None if o.ratio is None else lo <= o.ratio <= hi
                verdict = "n/a" if ok is None else "Effective" if ok else "Not effective"
                rows += [
                    [name, start, _n(o.derivative_start), _n(o.hypothetical_start), "", ""],
                    ["", end, _n(o.derivative_end), _n(o.hypothetical_end), "", ""],
                    [
                        "",
                        "Change",
                        _n(o.derivative_change),
                        _n(o.hypothetical_change),
                        _pct(o.ratio),
                        verdict,
                    ],
                ]
                colors += [
                    [None] * 6,
                    [None] * 6,
                    [None] * 5 + [GOOD if ok else BAD if ok is False else None],
                ]
                bold.append(len(rows) - 1)
            self.table(
                ("Test", "Fair value", "Derivative", "Hypothetical", "Ratio", "Result"),
                rows,
                (30, 42, 30, 30, 20, WIDTH - 152),
                ("L", "L", "R", "R", "R", "L"),
                colors,
                bold,
            )

        if res.regression is not None:
            self.regression()

    def regression(self):
        reg = self.res.regression
        self.heading(f"B3 | Regression analysis ({reg.n} simulated scenarios)", 8.5, ACCENT)
        if reg.slope is None:
            self.paragraph(f"Not computable: {reg.reason}.")
            return
        chart_w, chart_h = 62.0, 42.0
        self.need(chart_h + 4)
        top = self.y
        rows, colors = [], []
        for criterion, value, ok in reg.checks:
            rows.append([criterion, value, "Pass" if ok else "Fail"])
            colors.append([None, None, GOOD if ok else BAD])
        saved_width = WIDTH - chart_w - 4
        widths = (saved_width * 0.5, saved_width * 0.3, saved_width * 0.2)
        self.table(("Criterion", "Result", "Pass"), rows, widths, ("L", "R", "L"), colors)
        sign = "-" if reg.slope < 0 else "+"
        summary = (
            f"Fitted line y = {reg.intercept:,.2f} {sign} {abs(reg.slope):.4f} x; R-squared "
            f"{reg.r_squared:.4f}; standard error {reg.standard_error:,.2f}; {reg.n} "
            f"observations. Overall: {'hedge effective' if reg.passed else 'not effective'}."
        )
        h = self.height(summary, saved_width)
        self.text(MARGIN, self.y, saved_width, summary)
        self.y += h
        self.chart(MARGIN + WIDTH - chart_w, top, chart_w, chart_h)
        self.y = max(self.y, top + chart_h + 2)

    def chart(self, x, y, w, h):
        reg, p = self.res.regression, self.pdf
        self.box(x, y, w, h)
        xs = [pt.hypothetical_change for pt in reg.points]
        ys = [pt.derivative_change for pt in reg.points]
        span = max(max(abs(v) for v in xs + ys), 1e-9) * 1.1
        cx, cy, sx, sy = (
            x + w / 2,
            y + (h - 5) / 2 + 1,
            (w / 2 - 3) / span,
            ((h - 5) / 2 - 2) / span,
        )
        p.set_draw_color(*LINE)
        p.line(x + 2, cy, x + w - 2, cy)
        p.line(cx, y + 2, cx, y + h - 6)
        x0, x1 = min(xs), max(xs)
        p.set_draw_color(192, 0, 0)
        p.set_line_width(0.4)
        p.line(cx + x0 * sx, cy - reg.fitted(x0) * sy, cx + x1 * sx, cy - reg.fitted(x1) * sy)
        p.set_line_width(0.2)
        p.set_fill_color(31, 78, 121)
        p.set_draw_color(31, 78, 121)
        for vx, vy in zip(xs, ys):
            p.ellipse(cx + vx * sx - 0.7, cy - vy * sy - 0.7, 1.4, 1.4, "F")
        self.font(6, False, MUTED)
        p.set_xy(x, y + h - 5)
        p.cell(w, 4, _s("x: change in hypothetical | y: change in derivative"), align="C")

    def basis(self):
        res = self.res
        self.heading("B4 | Basis of the results (provisional, pending SME sign-off)", 8.5, ACCENT)
        items = [
            "Hypothetical derivative built from the loan terms: hedged amount, loan dates and "
            "frequency; fixed rate = the swap's fixed rate; floating spread NIL.",
            "Clean values = NPV - net accrued interest, in each leg's day count.",
            "All valuations by the Optima IRS engine on the market data of "
            f"{_d(res.reporting_date)}.",
        ]
        if res.retrospective:
            items += [
                "Fair value at designation taken as 0. Ratio = |change in derivative / "
                "change in hypothetical|, effective within 80%-125%.",
                "Prospective shocks scale the projected floating index rates by (1 +/- 5%); "
                "spreads, fixed legs and discount factors unchanged.",
            ]
        if res.regression is not None:
            items.append(
                "Regression: OLS with intercept on 16 simulated index-rate scenarios (-20% to "
                "+20%) on the reporting-date market data; R-squared >= 0.80, slope between "
                "-1.25 and -0.80, slope p-value < 0.05."
            )
        for i, item in enumerate(items, start=1):
            self.paragraph(f"{i}. {item}", 7.5, MUTED)


def write_het_pdf(
    res: HETResult, doc: Optional[Dict[str, Any]], path, overwrite: bool = False
) -> Path:
    """The PDF report: documentation ``doc`` (user fields; defaults where missing) plus
    the results of ``res``."""
    try:
        import fpdf  # noqa: F401
    except ImportError as exc:  # pragma: no cover - environment
        raise ReportError("the PDF report needs the fpdf2 package: pip install fpdf2") from exc
    if res.actual is None:
        raise ReportError("HET result has no valuations")
    path = Path(path)
    if path.suffix.lower() != ".pdf":
        raise ReportError(f"{path}: must be .pdf")
    if path.exists() and not overwrite:
        raise ReportError(f"{path} exists; not overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    report = _Report(res)
    groups = docs.report_rows(doc or {}, res)
    report.new_page(first=True)
    report.heading("Part A | Hedge documentation", gap=1)
    report.documentation([g for g in groups if g[0] < SIGNOFF_FROM])
    report.results()
    report.basis()
    report.heading("Part C | Sign-off")
    report.signoff([g for g in groups if g[0] >= SIGNOFF_FROM])
    report.pdf.output(str(path))
    return path
