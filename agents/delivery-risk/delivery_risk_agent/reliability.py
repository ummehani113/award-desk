"""
Step 1. How reliable is this supplier, learned from its own delivery history?

Two questions, each answered with "shrinkage" (few data points -> stay close
to the level above; many data points -> trust the supplier's own record):

  b) How often is it on time?      Beta distribution
  c) When late, by how many days?  lognormal distribution

Levels, from general to specific (each one is the prior for the next):

    industry  ->  supplier  ->  supplier x season  ->  supplier x season x item group

  on-time:  a = a_parent * k + weighted on-time orders
            b = b_parent * k + weighted late orders        (k = strength of the parent)
            score = a / (a + b), 90% range from the Beta distribution

  slip size (log days):
            mu    = (sum w*log(slip) + k*mu_parent) / (sum w + k)
            sigma = sqrt((sum w*(log(slip) - mu)^2 + k*sigma_parent^2) / (sum w + k))

Recent orders count more: weight = 0.5 ^ (age in months / 12).

Delays tagged as OUTSIDE factors (port, customs, fog ...) do not count against
the supplier: those risks are added separately in step 2 from risk_factors.csv.
"""

import math
from datetime import date

import numpy as np
from scipy import stats

from .remarks import tag_remark
from .schemas import Figure
from .timeline import season_of_month

INDUSTRY_ON_TIME = 0.80        # synthetic industry average
INDUSTRY_STRENGTH = 10         # worth 10 orders
CHILD_STRENGTH = 3             # each lower level starts from its parent, worth 3 orders
SLIP_PRIOR_MEDIAN_DAYS = 6
SLIP_PRIOR_SIGMA = 0.6
SLIP_STRENGTH = 3
GRACE_DAYS = 1                 # up to 1 day late still counts as on time
HALF_LIFE_MONTHS = 12

ITEM_GROUP = {"rebar": "steel", "structural_steel": "steel", "cable_tray": "steel",
              "cement": "civil", "rmc": "civil",
              "transformer": "electrical", "dg_set": "electrical", "ups": "electrical",
              "cable": "electrical", "fire_sealing": "electrical"}


def group_of(category):
    return ITEM_GROUP.get(category, "other")


def confidence_from_n(n_eff):
    return "high" if n_eff >= 15 else "medium" if n_eff >= 5 else "low"


class ReliabilityModel:
    """Learns from delivery_history.csv. `sample_slip` feeds the simulation in step 2."""

    source = "delivery_history.csv"

    def __init__(self, history, factors, reference_date, llm=None):
        self.reference = date.fromisoformat(reference_date)
        self.rows = []
        for h in history:
            label, how = tag_remark(h.remarks, factors, llm)
            promised = date.fromisoformat(h.promised_date)
            actual = date.fromisoformat(h.actual_date)
            days_late = (actual - promised).days
            late = days_late > GRACE_DAYS
            supplier_late = late and not label.startswith("external:")
            age_months = max(0.0, (self.reference - date.fromisoformat(h.order_date)).days / 30.44)
            self.rows.append({
                "order_id": h.order_id, "supplier": h.supplier_id, "category": h.category,
                "group": group_of(h.category),
                "season": season_of_month(date.fromisoformat(h.promised_date).month),
                "late": late, "supplier_late": supplier_late, "days_late": days_late,
                "label": label, "label_how": how, "remark": h.remarks,
                "weight": 0.5 ** (age_months / HALF_LIFE_MONTHS),
            })
        self._cache = {}

    # ------------------------------------------------------------------
    def _rows_for(self, supplier=None, season=None, group=None):
        return [r for r in self.rows
                if (supplier is None or r["supplier"] == supplier)
                and (season is None or r["season"] == season)
                and (group is None or r["group"] == group)]

    def node(self, supplier=None, season=None, group=None):
        """Posterior for one level; its parent is the same key with the last part removed."""
        key = (supplier, season, group)
        if key in self._cache:
            return self._cache[key]
        if supplier is None:
            p = INDUSTRY_ON_TIME
            parent = {"a": p * INDUSTRY_STRENGTH, "b": (1 - p) * INDUSTRY_STRENGTH,
                      "mu": math.log(SLIP_PRIOR_MEDIAN_DAYS), "sigma": SLIP_PRIOR_SIGMA}
            k = 1.0
        else:
            parent = (self.node() if season is None else
                      self.node(supplier) if group is None else self.node(supplier, season))
            strength = INDUSTRY_STRENGTH if season is None else CHILD_STRENGTH
            k = strength / (parent["a"] + parent["b"])
        rows = self._rows_for(supplier, season, group) if supplier is not None else []
        w_on = sum(r["weight"] for r in rows if not r["supplier_late"])
        w_late = sum(r["weight"] for r in rows if r["supplier_late"])
        a = parent["a"] * k + w_on
        b = parent["b"] * k + w_late

        slips = [(r["weight"], math.log(max(r["days_late"], 1))) for r in rows if r["supplier_late"]]
        sw = sum(w for w, _ in slips)
        mu = (sum(w * x for w, x in slips) + SLIP_STRENGTH * parent["mu"]) / (sw + SLIP_STRENGTH)
        var = (sum(w * (x - mu) ** 2 for w, x in slips) + SLIP_STRENGTH * parent["sigma"] ** 2) / (sw + SLIP_STRENGTH)
        node = {
            "a": a, "b": b, "mu": mu, "sigma": math.sqrt(var),
            "n_orders": len(rows), "n_effective": round(w_on + w_late, 2),
            "n_supplier_late": sum(1 for r in rows if r["supplier_late"]),
            "n_external_late": sum(1 for r in rows if r["late"] and not r["supplier_late"]),
        }
        self._cache[key] = node
        return node

    # ------------------------------------------------------------------
    def sample_slip(self, supplier, season, group, n, rng):
        """Supplier slip in days for n runs. Draws a fresh reliability per run from the Beta range,
        so a supplier with little history automatically gets a wider spread."""
        nd = self.node(supplier, season, group)
        r = rng.beta(nd["a"], nd["b"], n)
        late = rng.random(n) > r
        size = rng.lognormal(nd["mu"], nd["sigma"], n)
        return np.where(late, size, 0.0)

    def figure(self, supplier, season=None, group=None):
        nd = self.node(supplier, season, group)
        mean = nd["a"] / (nd["a"] + nd["b"])
        lo, hi = stats.beta.ppf([0.05, 0.95], nd["a"], nd["b"])
        level = "x".join(x for x in [supplier, season, group] if x)
        note = (f"{nd['n_orders']} orders at this level ({nd['n_supplier_late']} late through the supplier's "
                f"own fault, {nd['n_external_late']} late from outside causes, not counted against it); "
                f"90% range {lo:.0%} to {hi:.0%}")
        if nd["n_orders"] == 0:
            note += "; no history: industry prior only"
        return {
            "level": level or "industry",
            "on_time": Figure(mean, "probability",
                              f"{self.source}; Beta prior {INDUSTRY_ON_TIME:.0%} industry on-time "
                              f"(SYNTHETIC), shrinkage by level", confidence_from_n(nd["n_effective"]),
                              note=note).to_dict(),
            "range_90": [round(float(lo), 3), round(float(hi), 3)],
            "typical_slip_days_when_late": round(math.exp(nd["mu"]), 1),
            "n_orders": nd["n_orders"],
        }

    def summary(self, supplier):
        """Overall score + per season + per season x group, plus the tagged evidence rows."""
        seasons = ["Jan-Mar", "rest of year"]
        groups = sorted({r["group"] for r in self.rows if r["supplier"] == supplier})
        out = {
            "supplier_id": supplier,
            "overall": self.figure(supplier),
            "by_season": {s: self.figure(supplier, s) for s in seasons},
            "by_season_and_group": {f"{s} / {g}": self.figure(supplier, s, g)
                                    for s in seasons for g in groups},
            "evidence": [
                {"order_id": r["order_id"], "remark": r["remark"], "label": r["label"],
                 "days_late": r["days_late"]}
                for r in self.rows if r["supplier"] == supplier and r["late"]
            ],
        }
        if not any(r["supplier"] == supplier for r in self.rows):
            out["cold_start"] = "No past orders with this supplier: using the industry prior with a wide range."
        return out


class TruthModel:
    """Same interface as ReliabilityModel but uses the hidden true parameters.
    Only used by eval/ to create 'real' outcomes for scoring; never by the agent."""

    source = "hidden truth (evaluation only)"

    def __init__(self, truth):
        self.truth = truth

    def sample_slip(self, supplier, season, group, n, rng):
        story = self.truth["stories"][supplier]
        t = self.truth["story_truth"][story]
        on, med = t["on_time"], t["slip_median"]
        if story == "q1_steel_queue" and season == "Jan-Mar" and group == "steel":
            on, med = t["q1_steel_on_time"], t["q1_steel_slip_median"]
        late = rng.random(n) > on
        size = rng.lognormal(math.log(med), self.truth["slip_sigma"], n)
        return np.where(late, size, 0.0)
