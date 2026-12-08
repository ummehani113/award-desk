"""Figure: identical to the negotiation and delivery risk agents, so all agents share one format."""

from dataclasses import dataclass, asdict

CONFIDENCE_LEVELS = ("high", "medium", "low")


@dataclass
class Figure:
    """One number + its unit + where it came from + how sure we are."""
    value: float
    unit: str
    source: str
    confidence: str
    is_estimate: bool = True
    note: str = ""

    def to_dict(self):
        d = asdict(self)
        d["value"] = round(float(self.value), 4)
        return d
