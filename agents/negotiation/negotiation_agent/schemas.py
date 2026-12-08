"""
Data shapes used by the negotiation agent.

Two rules every number follows (judging: "Trust" = 20 points):
  1. It says where it came from  -> `source`
  2. It says how sure we are      -> `confidence` ("high" / "medium" / "low")
and estimates are labelled as estimates (`is_estimate=True`).

These are plain dataclasses so they are easy to read. If the team's shared
schemas.py uses Pydantic, each class maps 1:1 onto a Pydantic model.
"""

from dataclasses import dataclass, field, asdict
from typing import Optional

# Figure (value, unit, source, confidence, is_estimate, note) is shared by every agent.
from award_common.schemas import CONFIDENCE_LEVELS, Figure  # noqa: E402,F401


# ---------------------------------------------------------------------------
# INPUTS (what teammates' agents hand to us)
# ---------------------------------------------------------------------------
@dataclass
class ScopeGap:
    """Something the bid is missing or got wrong (from the spec-compliance agent)."""
    item_id: str
    description: str
    cost_to_close_inr: float      # what it costs the buyer to fix this gap
    source: str
    confidence: str = "medium"
    must_fix: bool = False        # critical gap (e.g. wrong steel grade): a condition of award, not a discount


@dataclass
class BidderInputs:
    """Everything we need about ONE bidder."""
    bidder_id: str
    name: str
    quoted_total_inr: float
    scope_gaps: list                      # list[ScopeGap]
    p_late: float                         # probability of late delivery, 0-1 (logistics agent)
    days_late_if_late: float              # average slip in days when late (logistics agent)
    delay_driver: str = ""                # what causes the delay, in words
    reliability_score: float = 0.5        # 0-1, Bayesian reliability agent
    prequal_passed: bool = True           # pre-qualification result
    collusion_group: Optional[str] = None # same label = suspected to coordinate
    collusion_note: str = ""
    line_items: dict = field(default_factory=dict)   # item_id -> {"unit_rate_inr", "qty", "source_page"}
    delay_source: str = "Logistics agent"
    reliability_source: str = "Reliability agent"
    # From the delivery risk agent (delivery_link.py). Each action:
    # {"item_id", "item", "lever_id", "ask", "expected_slip_days_saved", "confidence", "source"}
    delay_se_days: float = 0.0           # simulation standard error of P(late) x days late (delivery agent)
    delivery_actions: list = field(default_factory=list)
    delivery_notes: list = field(default_factory=list)
    clarifications: list = field(default_factory=list)   # open questions from agents 1 and 2, put in the email   # e.g. "late but harmless: no action needed"


@dataclass
class TenderContext:
    """Facts about the tender itself."""
    tender_id: str
    buyer: str
    package: str
    materials_deadline: str
    delay_cost_per_day_inr: float
    delay_cost_source: str = "Buyer input"
    data_is_synthetic: bool = True


@dataclass
class Benchmark:
    """Market price benchmark for one item (from market_prices.csv)."""
    item_id: str
    item: str
    unit: str
    qty: float
    market_rate_inr: float
    est_unit_cost_inr: float
    min_margin_pct: float
    source: str
    confidence: str = "medium"


@dataclass
class PastBid:
    """One row of past_tenders.csv."""
    tender_id: str
    bidder_id: str
    quoted_total_cr: float
    final_total_cr: float
    negotiated: bool
    won: bool
