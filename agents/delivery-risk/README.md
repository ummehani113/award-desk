# Award Desk: delivery risk agent

Part of **Award Desk** (Kaya AI Grand Challenge Ed. 2, Track 03). Other agents compare bids and
check specs. This agent answers: **will this supplier's materials arrive on time, what will slow
them down, and how many days does the project actually lose?**

> "B's generators arrive late in 92% of runs and delay the data hall in 88%. Port congestion at
> JNPT is 42% of the lost days. D's cable trays are late 60% of the time, but they have 70 days of
> spare time, so don't pay to expedite them."

All data is **synthetic**, and every supplier is fictional ("Demo Supplier A-E"). In production the
same code reads the buyer's goods-received records, the project schedule, the bids, and public
route and weather data.

## Run it (2 minutes)

```bash
pip install -r requirements.txt          # numpy, scipy, networkx (+ pytest, mcp)
python data/generate_synthetic_data.py   # (re)creates the CSV/JSON files in data/
python demo.py                           # readable printout; saves output/delivery_risk_report.json
python demo.py --agent-inputs ../negotiation-agent/data/agent_inputs.json
                                         # also writes output/agent_inputs.json for the negotiation agent
python -m pytest -q                      # 22 tests
python eval/evaluate.py                  # checks the agent against the hidden answer key, 2 scenarios
python -m delivery_risk_agent.mcp_server # expose as MCP tools
```

## What it does, per bidder (4 steps, details in `ARCHITECTURE.md`)

1. **Reliability from history.** On-time rate with a Beta prior, by supplier, season and item group,
   shrunk toward the level above when data is thin. Recent orders count more. Messy remarks are
   tagged first: delays caused by the port, customs or fog are **not** counted against the supplier,
   because step 2 adds those separately.
2. **Arrival simulation.** 10,000 runs per item through each route stage (production, sea, port,
   customs, road, rail). Outside delays come from `risk_factors.csv` and are checked against the
   **calendar month when the shipment reaches that stage**. Each run records which cause added
   how many days. Quotes below the normal lead time are flagged as optimistic.
3. **Project impact.** CPM on the schedule, then the schedule is replayed in every run: an
   activity can't start until its materials have arrived. Result: P(project slips), the average
   slip, and which item and cause drove it. Items that are late but have spare time are shown as
   **late but harmless**.
4. **Actions + honesty checks.** Only levers that target the real cause (order earlier,
   air-freight, rail), each valued as slip days saved x delay cost minus its cost. Sensitivity:
   every risk factor halved and doubled; if the bidder ranking flips, confidence drops to low.

## Demo result (synthetic data centre tender, Rs 15 lakh per day of delay)

| Bidder | Hidden story | P(project late) | Avg slip when late | Driver found | Action |
|---|---|---|---|---|---|
| A | Year-end rebar mill queue | 31% | 6.7 days | Rebar (I01), supplier slip | Dispatch 3 days earlier: production leaves Jan-Mar (44% on time) for the rest of the year (77%) |
| B | Imported generator engine | 91% | 9.9 days | Generators (I06): port 42%, supplier 25%, transit 17%, customs 16% | Order earlier or air-freight; optimistic UPS quote flagged |
| C | Reliable | 1% | 4.4 days | No item likely to delay the project | None |
| D | Fog on north India route | 4% | 3.5 days | Trays late 60% of runs, 0% project impact | "No action needed: 70 days of spare time" |

New supplier E (no history): industry prior 80%, 90% range 57% to 96%, flagged for review.

## Evaluation (`python eval/evaluate.py`)

The agent runs on the CSV files only; the script then opens the hidden answer key.

- **Story checks: 20/20 pass** on the demo scenario **and** on a second scenario with a new seed and
  the stories swapped between suppliers (e.g. C gets the imported engine). That second scenario is
  the proof that nothing is hard-coded.
- **Calibration:** "reality" = 5,000 deliveries simulated from the true supplier behaviour.
  The agent's P(late) is close for B (0.91 vs 0.88), C and the swapped scenario. **Known weakness:**
  for A it says 0.31 when the truth is 0.48, because only 11 of A's past orders were Jan-Mar steel,
  so shrinkage pulls the estimate toward A's average. More history fixes this; we chose not to tune
  the prior to the answer key.

## Files

```
delivery_risk_agent/
  schemas.py      Figure(value, unit, source, confidence, is_estimate), same as the negotiation agent
  remarks.py      step 1a: tag history remarks (keyword rules; optional LLM, label must be from a fixed list)
  reliability.py  step 1b/c: Beta on-time rate + lognormal slip size, shrinkage by level, recency weights
  simulate.py     step 2: stage-by-stage arrival, month-aware risk factors, per-cause records
  schedule.py     step 3a: CPM, need-by dates, spare time, vectorised replay, cause tracing
  impact.py       step 3b: P(late), slip, delay driver, per-item verdicts, flags
  actions.py      step 4a: levers matched to causes, re-simulated with the same random numbers
  checks.py       step 4b: sensitivity (each factor x0.5 / x2)
  agent.py        DeliveryRiskAgent, tool_* functions, negotiation hand-off
  mcp_server.py   the tools as MCP tools
  loaders.py, timeline.py, money.py
data/
  generate_synthetic_data.py   makes everything below (edit stories / numbers here)
  tender.json, items.csv, bid_lead_times.csv, delivery_history.csv, routes.csv,
  risk_factors.csv, lead_time_norms.csv, schedule.csv, levers.csv
eval/
  evaluate.py, hidden_truth.json, scenario_swapped/ (data + its answer key), results.json
tests/test_delivery_risk.py    maths, every edge case, the negotiation contract
demo.py                        readable printout
```

## MCP tools

| Tool | Step | Returns |
|---|---|---|
| `get_reliability(supplier_id)` | 1 | on-time score overall / per season / per season x group, 90% range, tagged evidence rows |
| `simulate_arrival(bidder_id, item_id)` | 2 | promised vs P50/P80 arrival, need-by, spare time, P(late), P(delays project) |
| `project_impact(bidder_id)` | 3 | P(project late), slip, delay driver, slip days by cause, per-item verdicts |
| `suggest_actions(bidder_id)` | 4 | levers valued in rupees |
| `delivery_risk_report()` | all | full report + sensitivity + negotiation fields |

## Plugging into the negotiation agent

`output/negotiation_inputs.json` (or `report["negotiation_inputs"]`) has exactly the fields her
`agent_inputs.json` reads: `p_late`, `days_late_if_late`, `delay_driver`, `delay_source`,
`reliability_score`, `reliability_source`, plus `expected_slip_se_days` (simulation standard error of
the expected slip, std / sqrt(runs), so the negotiation agent can tell a real gap from a simulation
tie). `demo.py --agent-inputs PATH` writes a copy of her file with only those fields replaced.

`run_award_desk.py` also hands the **full report** to the negotiation agent in-process: each
bidder's `actions` (dispatch earlier, air-freight, road to rail, with slip days saved) become levers
in its deals and emails, and "late but harmless" rows are shown but never negotiated.

In the combined repo (`run_award_desk.py`) this is done automatically, and her demo numbers, tests
and dates have been updated to match the real chain (see `agents/negotiation/README.md`).

## Edge cases

| Case | What happens |
|---|---|
| New supplier, no history | Industry prior, wide range, low confidence, `cold_start` note |
| Remark can't be tagged | `unknown`, counted against the supplier; optional LLM may relabel from the fixed list only |
| Route missing | Typical road days, no city assumed, item flagged, needs human review |
| No quoted lead time | Category norm (p50), flagged, needs human review |
| Item not in the schedule | Only arrival risk; impact not computed; needs human review |
| PO date after need-by | Flagged as certain to be late |
| Loop in the schedule | Agent stops; report says which activities loop; needs human review |
| Ranking flips in sensitivity | Confidence low, names the factor |

## Models, cost and speed

No LLM is needed. An optional local LLM (Ollama, `remarks.ollama_llm()`) can label remarks the
keyword rules miss; its answer is accepted only if it is one of the allowed labels. Everything
else is numpy / scipy / networkx. A full run for 4 bidders with 10,000 runs each, actions and
sensitivity takes about 2 seconds on a laptop and costs nothing.

## Built / Planned

| Built | Planned |
|---|---|
| Beta reliability by supplier, season, item group; recency; cold start | Per-item-category slip sizes when history is large enough |
| Remark tagging that keeps outside delays off the supplier's record | Learn risk factor probabilities from tagged history |
| 10,000-run stage-by-stage simulation, month-aware factors | Real route distances (OpenStreetMap) and weather (IMD) feeds |
| CPM replay in every run, cause tracing, late-but-harmless verdicts | Partial deliveries and split orders |
| Cause-matched levers valued in rupees; sensitivity checks | Cost-optimised combination of levers |
| MCP tools, 22 tests, 2-scenario evaluation with Brier scores | |
