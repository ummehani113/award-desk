# Award Desk: game-theory negotiation agent

Part of **Award Desk** (Kaya AI Grand Challenge Ed. 2, Track 03). Other agents decide *who is
cheapest after risk*. This agent works out **how to make a losing bid win**, and drafts the
email that asks for it.

> "A ranks first by less than the simulation's own error, and it is collusion-flagged, so it is held
> and C is the working winner. B is ₹1.29 crore behind C, mostly because its generators will
> probably be late: if it includes freight and dispatches the generators 20 days earlier, it wins,
> with no price cut. Here's the email."

All data is **synthetic**, and every supplier is fictional ("Demo Supplier A–D"). In production
the same code would read public price indices, the buyer's past tenders and MCA/GeM data.

## Run it (2 minutes)

```bash
pip install -r requirements.txt        # only pytest + mcp; the agent itself is plain Python
python data/generate_synthetic_data.py # (re)creates the CSV files and agent_inputs_stub.json in data/
python demo.py                         # prints ranking, deals, emails; saves output/negotiation_report.json
python demo.py --delay-cost 1600000    # slider: at ₹16 lakh a day of delay, C also ranks above A
python demo.py --delivery-report ../delivery-risk/output/delivery_risk_report.json
                                       # add the delivery risk agent's levers (the chain does this in-process)
python -m pytest -q                    # 35 tests
python -m negotiation_agent.mcp_server # expose as MCP tools (for Claude Desktop etc.)
```

## What it does, per bidder

1. **Estimates room to drop price**, three independent ways (see `MATHS_EXPLAINER.md`):
   cost floor (market benchmark), sealed-bid auction theory, past negotiation history.
   It blends them, never above the cost floor, and states a confidence level.
2. **Computes break-even deals** against the current winner, one lever at a time:
   price cut, fixing each scope gap at no charge, and the **delivery risk agent's own levers**
   (dispatch earlier, air-freight, road to rail), each worth slip days saved × cost per day.
   Then it builds a **combined deal** (gaps, then one delivery lever, then price within the
   realistic room). Without delivery levers it falls back to a generic "deliver N days earlier".
3. **Finds the delay-cost tipping point** ("C beats A if a day of delay costs more than ₹15.64 lakh").
4. **Tells you what to ask the winner** (best-and-final), based on the best credible rival offer.
5. **Winner = best bid without a collusion flag.** A flagged bid that ranks higher is shown and
   held (`held_above_winner`), and never used to pressure the clean bidders.
6. **Statistical tie check.** If the gap between the winner and the closest bid is smaller than the
   delivery simulation's 95% error band, it says "statistical tie" instead of quoting a winner margin.
7. **Must-fix gaps** (from the spec compliance agent) are conditions of award: they still count in
   the cost, but a price cut alone can never win, every deal starts by fixing them, and the email
   lists them as conditions.
8. **Drafts emails** from a fixed template, with must-fix gaps stated once as conditions of award and
   a "please also confirm" section built from agents 1 and 2's open questions. An optional local LLM can polish wording, but code
   rejects the polish if any number changed. Emails never name rivals or their prices.

## Demo result (full chain, synthetic data centre tender, ₹15 lakh/day delay cost)

Produced by `python run_award_desk.py` at the repo root: the bid intelligence, spec compliance and
delivery risk agents fill `data/agent_inputs.json`, then this agent runs.

| Rank | Bidder | Quoted | Risk-adjusted | Outcome |
|---|---|---|---|---|
| 1 | A | ₹48.65 cr (cheapest) | ₹50.05 cr | Fire sealing excluded + **must fix** Fe500 steel (₹1.08 cr gaps). Collusion flag: **held**, no email |
| 2 | **C (winner)** | ₹50.05 cr | ₹50.06 cr | Best unflagged bid. Best-and-final email: ~₹71.9 lakh off (B's recommended deal would beat C by that much) + confirm misprinted line I08 |
| 3 | D | ₹49.84 cr | ₹50.56 cr | Missing sealing + **must fix** 400 kVA UPS. Collusion flag: **held** |
| 4 | B | ₹49.24 cr | ₹51.36 cr | Email: include freight + dispatch generators 20 days earlier (beats C by ~₹71 lakh, no price cut); fire seal as a condition; state the generator's power factor |

Status: `needs_human_review`: A is held above the winner, and A vs C is a statistical tie (gap
₹1.29 lakh, simulation error ±₹1.50 lakh). The placeholder inputs (`data/agent_inputs_stub.json`) give the older
story (C first by ₹1.21 crore) and are what the unit tests use.

## Files

```
negotiation_agent/
  schemas.py      data shapes; every number is a Figure(value, unit, source, confidence, is_estimate)
  risk_cost.py    risk-adjusted cost = price + scope gaps + P(late) x days late x cost/day
  room.py         3 ways to estimate negotiation room + the blend
  break_even.py   ranking, break-even levers, combined deal, edge cases, winner ask
  emails.py       email templates, LLM polish with number check, optional Ollama helper
  agent.py        run_negotiation(...) + tool_* functions (dict in, dict out)
  mcp_server.py   the tool functions as MCP tools
  loaders.py      reads data/ files
  money.py        ₹ lakh / crore formatting
data/
  generate_synthetic_data.py   makes everything below (edit numbers here)
  market_prices.csv            benchmark rate, estimated cost, minimum margin per item
  bids_line_items.csv          each bid's line items with page citations
  past_tenders.csv             6 past tenders (A and D take turns winning)
  agent_inputs.json            REAL values from the other agents (written by run_award_desk.py)
  agent_inputs_stub.json       placeholder values (used by the unit tests; written by the generator)
tests/test_negotiation.py      maths, every edge case, LLM safety
demo.py                        readable printout
```

## Plugging in teammates' agents

`python run_award_desk.py` at the repo root fills `data/agent_inputs.json` from the real agents. Or call
`negotiation_agent.agent.run_from_dicts(tender_dict, bidder_dicts)` with the same keys:

| Key per bidder | Comes from | Meaning |
|---|---|---|
| `quoted_total_inr` | extraction | bid total |
| `scope_gaps[]` (`item_id`, `description`, `cost_to_close_inr`, `source`, `confidence`, optional `must_fix`) | bid intelligence (missing items, GST, freight) + spec compliance (technical, `must_fix`) | what's missing or wrong, priced |
| `p_late`, `days_late_if_late`, `delay_driver` | logistics Monte Carlo | chance of being late, average slip, cause |
| `reliability_score` | Bayesian reliability agent | 0–1 (shown; feed it into `p_late` upstream) |
| `prequal_passed` | pre-qual | `false` excludes the bid |
| `collusion_group`, `collusion_note` | collusion check | same label = suspected coordination; deals and emails held |

Tender keys: `delay_cost_per_day_inr` (the slider), `materials_deadline`, `buyer`, `package`.

**MCP note:** the current `mcp` package (2.x) renamed `FastMCP` to `MCPServer`
(`from mcp.server.mcpserver import MCPServer`). `mcp_server.py` handles both versions.

## Edge cases (from the team's table)

| Case | What happens |
|---|---|
| Collusion flag | Deal computed but `withheld`; no email; warning says "flag, not an accusation" |
| Failed pre-qual | Excluded from ranking and deals |
| Single bidder | `needs_human_review`, "consider re-tendering" |
| Top two within 2% | `needs_human_review`, "too close to call" |
| No lever or realistic combination works (or price cut > 15%) | `no_realistic_deal`, no email |
| New supplier, no history | History method uses market average, confidence low |
| LLM offline or changes a number | Template used, reason logged |
| Must-fix gap | Still costed; price-only lever `not_allowed`; fixed first in every deal; listed as a condition of award in the email |

## Built / Planned

| Built | Planned |
|---|---|
| Three-method room estimate with confidence | Learn margins per supplier from real past tenders |
| Break-even per lever + combined deal + delay tipping point | Multi-round negotiation (counter-offer handling) |
| Winner best-and-final ask from credible rival offers | Split-award deals (feed into the optimizer) |
| Template emails, LLM polish with number check | Real price index feed (WPI) instead of synthetic benchmark |
| Must-fix gaps as conditions of award | |
| MCP tools, 35 tests | |

## Changes made when the four agents were combined (for review)

- `schemas.py`: `ScopeGap.must_fix` (default False).
- `break_even.py`: must-fix rules (price-only lever `not_allowed`, must-fix gaps first in every deal,
  `conditions_of_award` in the result).
- `emails.py`: "Conditions of award" in both email types; the delivery schedule wording.
- `loaders.py`: `load_demo_inputs(data_dir, inputs_file=...)` so tests can use the stub file.
- `data/generate_synthetic_data.py`: writes `agent_inputs_stub.json`; phased dates
  (first materials 11 Jan 2027, last 23 May 2027) instead of a single 31 Mar deadline.
- `tests/test_negotiation.py`: the risk-adjusted-cost test reads the inputs instead of hard-coding
  0.85 and 35; tests use the stub file; 2 new must-fix tests.
