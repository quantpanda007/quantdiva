"""Regression Analysis for HET: a simple, simulated-scenario (prospective) regression.

ASSUMPTIONS (PROVISIONAL, stated on the workbook's Notes and Regression sheets):

1. Data. Optima holds one market data snapshot (the reporting date), so there is no
   history to regress on. The observations are SIMULATED scenarios on that snapshot.
2. Scenarios. The same shock mechanism as the prospective dollar offset: the projected
   floating index rates of both swaps are scaled by (1 + s); spreads, fixed legs and
   discount factors unchanged. s runs from -20% to +20% in steps of 2.5%, excluding 0
   (16 observations). No repricing beyond the engine's own cashflow rows.
3. Variables. x = change in the hypothetical derivative's clean fair value, y = change in
   the actual derivative's clean fair value, both measured from the reporting-date clean
   value (as in the prospective test).
4. Model. Ordinary least squares with an intercept: y = a + b x.
5. Acceptance (all three must hold): R-squared >= 0.80; slope b between -1.25 and -0.80;
   slope significant, p-value < 0.05.
6. If x does not vary (no change in the hypothetical), the regression is not computable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from services.het.contract import SwapValuation

SCENARIOS: Tuple[float, ...] = tuple(
    round(-0.20 + 0.025 * i, 4) for i in range(17) if round(-0.20 + 0.025 * i, 4) != 0.0
)
R2_MIN = 0.80
SLOPE_RANGE = (-1.25, -0.80)
P_MAX = 0.05

ASSUMPTIONS = (
    "Regression data: simulated scenarios on the reporting-date snapshot (Optima has no "
    "market data history).",
    "Regression scenarios: projected floating index rates of both swaps scaled by (1 + s), "
    "s = -20% to +20% in 2.5% steps, excluding 0 (16 observations); spreads, fixed legs and "
    "discount factors unchanged (same mechanism as the prospective shocks).",
    "Regression variables: x = change in the hypothetical's clean fair value, y = change in "
    "the actual derivative's clean fair value, both from the reporting-date clean value.",
    "Regression model: ordinary least squares with intercept, y = a + b x.",
    f"Regression acceptance: R-squared >= {R2_MIN:.2f}; slope between {SLOPE_RANGE[0]:.2f} "
    f"and {SLOPE_RANGE[1]:.2f}; slope p-value < {P_MAX:.2f}. All three must hold.",
)


@dataclass(frozen=True)
class RegressionPoint:
    shock: float
    hypothetical_change: float  # x
    derivative_change: float  # y


@dataclass
class RegressionResult:
    points: List[RegressionPoint] = field(default_factory=list)
    slope: Optional[float] = None
    intercept: Optional[float] = None
    r_squared: Optional[float] = None
    p_value: Optional[float] = None
    slope_std_error: Optional[float] = None
    intercept_std_error: Optional[float] = None
    reason: Optional[str] = None  # set when not computable

    # standard OLS output (Excel "Regression" tool layout); None when not computable
    @property
    def n(self) -> int:
        return len(self.points)

    @property
    def multiple_r(self) -> Optional[float]:
        return None if self.r_squared is None else self.r_squared**0.5

    @property
    def adjusted_r_squared(self) -> Optional[float]:
        if self.r_squared is None or self.n <= 2:
            return None
        return 1.0 - (1.0 - self.r_squared) * (self.n - 1) / (self.n - 2)

    def fitted(self, x: float) -> Optional[float]:
        return None if self.slope is None else self.intercept + self.slope * x

    @property
    def standard_error(self) -> Optional[float]:
        """Standard error of the regression, sqrt(SSE / (n - 2))."""
        if self.slope is None or self.n <= 2:
            return None
        sse = sum(
            (p.derivative_change - self.fitted(p.hypothetical_change)) ** 2 for p in self.points
        )
        return (sse / (self.n - 2)) ** 0.5

    def coefficient_table(
        self,
    ) -> List[Tuple[str, float, float, Optional[float], Optional[float], float, float]]:
        """(name, coefficient, std error, t stat, p-value, lower 95%, upper 95%)."""
        from scipy import stats

        if self.slope is None:
            return []
        q = float(stats.t.ppf(0.975, self.n - 2))
        rows = []
        for name, coef, se in (
            ("Intercept (a)", self.intercept, self.intercept_std_error),
            ("Slope (b)", self.slope, self.slope_std_error),
        ):
            t = coef / se if se else None
            p = (
                float(2 * stats.t.sf(abs(t), self.n - 2))
                if t is not None
                else (0.0 if coef else None)
            )
            rows.append((name, coef, se, t, p, coef - q * se, coef + q * se))
        return rows

    @property
    def checks(self) -> List[Tuple[str, str, bool]]:
        """(criterion, value, passed) for each acceptance criterion."""
        if self.slope is None:
            return []
        return [
            (f"R-squared >= {R2_MIN:.2f}", f"{self.r_squared:.4f}", self.r_squared >= R2_MIN),
            (
                f"Slope in [{SLOPE_RANGE[0]:.2f}, {SLOPE_RANGE[1]:.2f}]",
                f"{self.slope:.4f}",
                SLOPE_RANGE[0] <= self.slope <= SLOPE_RANGE[1],
            ),
            (f"Slope p-value < {P_MAX:.2f}", f"{self.p_value:.2e}", self.p_value < P_MAX),
        ]

    @property
    def passed(self) -> Optional[bool]:
        checks = self.checks
        return None if not checks else all(ok for _, _, ok in checks)

    @property
    def status(self) -> str:
        if self.slope is None:
            return f"NOT COMPUTABLE: {self.reason}"
        verdict = "PASSED" if self.passed else "FAILED"
        return (
            f"{verdict} (R-squared {self.r_squared:.4f}, slope {self.slope:.4f}, "
            f"p-value {self.p_value:.2e}, {len(self.points)} simulated scenarios)"
        )


def run_regression(actual: SwapValuation, hypothetical: SwapValuation) -> RegressionResult:
    """Simulated-scenario regression of the derivative on the hypothetical (see module doc)."""
    from scipy import stats

    from services.het.valuation import summarise

    result = RegressionResult()
    for s in SCENARIOS:
        a = summarise("Actual", actual.trade_inputs, actual.priced, s)
        h = summarise("Hypothetical", hypothetical.trade_inputs, hypothetical.priced, s)
        result.points.append(
            RegressionPoint(s, h.clean - hypothetical.clean, a.clean - actual.clean)
        )
    x = [p.hypothetical_change for p in result.points]
    y = [p.derivative_change for p in result.points]
    if max(x) - min(x) <= 1e-9 * max(1.0, max(abs(v) for v in x)):
        result.reason = "the hypothetical's fair value does not change across the scenarios"
        return result
    fit = stats.linregress(x, y)
    result.slope = float(fit.slope)
    result.intercept = float(fit.intercept)
    result.r_squared = float(fit.rvalue) ** 2
    result.p_value = float(fit.pvalue)
    result.slope_std_error = float(fit.stderr)
    result.intercept_std_error = float(fit.intercept_stderr)
    return result
