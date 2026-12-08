"""
Step 3a. The project schedule as a graph, and the Critical Path Method (CPM).

Each activity has a duration and predecessors. The normal plan is a forward
pass (earliest start / finish) and a backward pass (latest start / finish):

    ES(a) = max(EF of predecessors)            EF(a) = ES(a) + duration
    LF(a) = min(LS of successors)              LS(a) = LF(a) - duration
    spare time (float) = LS - ES               critical path = activities with float 0

An item's need-by date is the earliest start of the first activity that uses
it, minus the site handling days.

Replay (used in every simulation run): the same forward pass with one extra
rule, done for all runs at once with numpy:

    start(a) = max( planned start,  finish of every predecessor,
                    arrival of every material it needs + handling days )

    project slip = new finish of the final milestone - planned finish

The replay also records, per run, WHICH constraint set each start date, so
impact.py can trace a late finish back to the material that caused it.
"""

import networkx as nx
import numpy as np


class ScheduleError(Exception):
    """Raised when the schedule cannot be used (e.g. a loop). The agent hands this to a human."""


class Schedule:
    def __init__(self, activities, handling_days):
        self.acts = {a.activity_id: a for a in activities}
        self.handling = float(handling_days)
        g = nx.DiGraph()
        g.add_nodes_from(self.acts)
        for a in activities:
            for p in a.predecessors:
                if p not in self.acts:
                    raise ScheduleError(f"{a.activity_id} depends on unknown activity {p}")
                g.add_edge(p, a.activity_id)
        if not nx.is_directed_acyclic_graph(g):
            cycle = nx.find_cycle(g)
            raise ScheduleError("schedule has a loop: " + " -> ".join(u for u, _ in cycle))
        self.graph = g
        self.order = list(nx.topological_sort(g))
        milestones = [a for a in self.order if self.acts[a].is_milestone]
        sinks = [a for a in self.order if g.out_degree(a) == 0]
        self.final = (milestones or sinks)[-1]
        self._baseline()

    def _baseline(self):
        es, ef = {}, {}
        for a in self.order:
            es[a] = max([ef[p] for p in self.acts[a].predecessors], default=0.0)
            ef[a] = es[a] + self.acts[a].duration_days
        finish = ef[self.final]
        lf, ls = {}, {}
        for a in reversed(self.order):
            succ = list(self.graph.successors(a))
            lf[a] = min([ls[s] for s in succ], default=finish)
            ls[a] = lf[a] - self.acts[a].duration_days
        self.es, self.ef, self.ls, self.lf = es, ef, ls, lf
        self.float = {a: round(ls[a] - es[a], 6) for a in self.order}
        self.finish = finish

    # ------------------------------------------------------------------
    def users_of(self, item_id):
        return [a for a in self.order if item_id in self.acts[a].materials]

    def items(self):
        return sorted({m for a in self.acts.values() for m in a.materials})

    def need_by(self, item_id):
        users = self.users_of(item_id)
        return None if not users else min(self.es[a] for a in users) - self.handling

    def item_float(self, item_id):
        users = self.users_of(item_id)
        return None if not users else min(self.float[a] for a in users)

    def critical_path(self):
        return [a for a in self.order if abs(self.float[a]) < 1e-9]

    # ------------------------------------------------------------------
    def replay(self, arrivals):
        """arrivals: {item_id: array of arrival days}. Returns slip array and the binding constraints."""
        n = len(next(iter(arrivals.values())))
        ef = {}
        binding = {}  # activity -> (labels list, argmax index array)
        for a in self.order:
            act = self.acts[a]
            labels = [("plan", None)]
            cands = [np.full(n, self.es[a])]
            for p in act.predecessors:
                labels.append(("pred", p))
                cands.append(ef[p])
            for m in act.materials:
                if m in arrivals:
                    labels.append(("item", m))
                    cands.append(arrivals[m] + self.handling)
            stack = np.vstack(cands)
            idx = np.argmax(stack, axis=0)  # ties -> earlier label (plan, then predecessors)
            start = stack[idx, np.arange(n)]
            ef[a] = start + act.duration_days
            binding[a] = (labels, idx)
        slip = np.maximum(ef[self.final] - self.finish, 0.0)
        return slip, binding

    def trace_cause(self, binding, run):
        """Follow what set each start date, from the final milestone back to a late material."""
        a = self.final
        for _ in range(len(self.order) + 1):
            labels, idx = binding[a]
            kind, ref = labels[idx[run]]
            if kind == "item":
                return ref
            if kind == "plan":
                return None
            a = ref
        return None
