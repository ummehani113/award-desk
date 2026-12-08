"""
Data shapes used by the delivery risk agent.

Same two rules as the negotiation agent, for every number:
  1. It says where it came from  -> `source`
  2. It says how sure we are      -> `confidence` ("high" / "medium" / "low")
and estimates are labelled as estimates (`is_estimate=True`).

`Figure` is identical to the negotiation agent's, so both agents share one format.
"""

from dataclasses import dataclass, field, asdict

# Figure (value, unit, source, confidence, is_estimate, note) is shared by every agent.
from award_common.schemas import CONFIDENCE_LEVELS, Figure  # noqa: E402,F401


@dataclass
class Tender:
    tender_id: str
    buyer: str
    package: str
    po_date: str
    project_start: str
    site_handling_days: int
    delay_cost_per_day_inr: float
    delay_cost_source: str = "Buyer input"
    materials_deadline: str = ""
    data_is_synthetic: bool = True


@dataclass
class Item:
    item_id: str
    name: str
    category: str


@dataclass
class Quote:
    bidder_id: str
    item_id: str
    lead_weeks: float
    source: str


@dataclass
class Leg:
    """One stage of a route: production, sea, port, customs, road, rail or air."""
    leg_order: int
    stage: str
    origin: str
    destination: str
    base_days: float
    tags: tuple
    source: str = ""


@dataclass
class RiskFactor:
    factor_id: str
    name: str
    stage: str
    tag: str
    months: tuple          # empty tuple = all months
    probability: float
    min_days: float
    typical_days: float
    max_days: float
    source: str = ""

    def applies_to(self, leg):
        return self.stage == leg.stage and self.tag in leg.tags


@dataclass
class Norm:
    category: str
    p10_weeks: float
    p50_weeks: float
    p90_weeks: float
    source: str = ""


@dataclass
class Activity:
    activity_id: str
    name: str
    duration_days: float
    predecessors: tuple
    materials: tuple
    is_milestone: bool = False


@dataclass
class Lever:
    lever_id: str
    name: str
    acts_on_stage: str
    cost_inr: float
    new_leg: str
    source: str = ""


@dataclass
class HistoryRow:
    order_id: str
    supplier_id: str
    category: str
    order_date: str
    promised_date: str
    actual_date: str
    qty_ordered: float
    qty_received: float
    remarks: str
    source: str = ""


@dataclass
class Context:
    """Everything the agent reads, loaded once."""
    tender: Tender
    items: dict                                  # item_id -> Item
    quotes: dict                                 # (bidder, item) -> Quote
    routes: dict                                 # (bidder, item) -> [Leg]
    factors: list                                # [RiskFactor]
    norms: dict                                  # category -> Norm
    activities: list                             # [Activity]
    levers: dict                                 # lever_id -> Lever
    history: list                                # [HistoryRow]
    bidders: list = field(default_factory=list)  # bidder ids found in the bids
    data_dir: str = ""
