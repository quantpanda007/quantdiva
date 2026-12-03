"""HET input and result types (source-independent)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

# Method Rules: user selection -> backend operations, in order (cumulative).
METHODS: Dict[str, Tuple[str, ...]] = {
    "Critical Terms Match": ("Critical Terms Match",),
    "Dollar Offset": ("Critical Terms Match", "Dollar Offset"),
    "Regression Analysis": ("Critical Terms Match", "Dollar Offset", "Regression Analysis"),
}


class HETInputError(ValueError):
    """The HET inputs cannot be used; every problem is listed."""

    def __init__(self, issues: List[str], source: str = "HET inputs"):
        self.issues = list(issues)
        self.source = source
        super().__init__(f"{source}: " + "; ".join(self.issues))


@dataclass(frozen=True)
class LoanDetails:
    """The Loan Details sheet. Empty cells are None; nothing is defaulted."""

    optima_id: Optional[str]
    transaction_id: Optional[str]
    currency: Optional[str]
    notional: Optional[float]
    drawdown_rate: Optional[float]
    start_date: Optional[date]
    effective_date: Optional[date]
    maturity_date: Optional[date]
    coupon_benchmark: Optional[str]
    spread_bp: Optional[float]
    repayment_frequency: Optional[str]
    drawdown_frequency: Optional[str]
    day_count: Optional[str]
    arrear_advance: Optional[str]
    stub_start_date: Optional[date]
    stub_end_date: Optional[date]
    source: str = ""

    @property
    def hedged_amount(self) -> Optional[float]:
        if self.notional is None or self.drawdown_rate is None:
            return None
        return self.notional * self.drawdown_rate


@dataclass(frozen=True)
class TermCheck:
    """One Critical Terms Match comparison."""

    term: str
    loan: Any
    derivative: Any
    status: str  # "Match" | "Mismatch" | "Not compared"
    note: str = ""


@dataclass(frozen=True)
class CriticalTermsResult:
    checks: List[TermCheck]

    @property
    def passed(self) -> bool:
        return all(c.status != "Mismatch" for c in self.checks)


@dataclass(frozen=True)
class SwapValuation:
    """One swap valued by the IRS engine, with accrued and clean values."""

    label: str  # "Actual" | "Hypothetical"
    trade_inputs: Dict[str, Any]  # exactly what was priced (TradeInputs)
    priced: Any  # services.irs_inputs.pricing.PricedTrade
    pay_leg: str  # "fixed" | "floating"
    pv_pay: float
    pv_receive: float
    npv: float
    accrued_pay: float
    accrued_receive: float
    shock: float = 0.0  # relative shock applied to projected floating rates

    @property
    def net_accrued(self) -> float:
        return self.accrued_pay + self.accrued_receive

    @property
    def clean(self) -> float:
        return self.npv - self.net_accrued


@dataclass(frozen=True)
class OffsetResult:
    """Dollar offset of the derivative against the hypothetical derivative."""

    name: str
    derivative_start: float
    derivative_end: float
    hypothetical_start: float
    hypothetical_end: float

    @property
    def derivative_change(self) -> float:
        return self.derivative_end - self.derivative_start

    @property
    def hypothetical_change(self) -> float:
        return self.hypothetical_end - self.hypothetical_start

    @property
    def ratio(self) -> Optional[float]:
        if self.hypothetical_change == 0:
            return None
        return abs(self.derivative_change / self.hypothetical_change)


@dataclass
class HETResult:
    loan: LoanDetails
    method: str
    steps_run: List[str]
    designation_date: date
    reporting_date: date
    critical_terms: Optional[CriticalTermsResult] = None
    actual: Optional[SwapValuation] = None
    hypothetical: Optional[SwapValuation] = None
    shocked: Dict[str, SwapValuation] = field(default_factory=dict)  # e.g. "actual+5%"
    retrospective: Optional[OffsetResult] = None
    prospective: Dict[str, OffsetResult] = field(default_factory=dict)  # "+5%", "-5%"
    regression_status: Optional[str] = None
    designation_values: Dict[str, Any] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    test_case: Optional[str] = None  # IRS input workbook sheet of the actual derivative
    regression: Optional[Any] = None  # services.het.regression.RegressionResult
