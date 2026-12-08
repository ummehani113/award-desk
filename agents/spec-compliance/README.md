# Award Desk: spec compliance agent

Part of **Award Desk** (Kaya AI Grand Challenge Ed. 2, Track 03). This agent reads the spec and
every supplier datasheet and mill test certificate, and answers: **does each offered product meet
the spec, line by line? If not, what is the gap, what does it cost to fix, and what else would comply?**

> "A quotes Fe500 where clause 3.2 needs Fe500D, and heat HA102 on its mill certificate has 14.5%
> elongation (needs 16%). Must fix: Rs 62.6 lakh. Two catalogue bars comply, the fastest in 3 weeks.
> D's bid line says 500 kVA but its UPS datasheet says 400 kVA. B states its generator in kWe with no
> power factor, so nobody can check it against 2,000 kVA: ask B."

All data is **synthetic**; makes and models are fictional. Demo bid lines are the negotiation
agent's `bids_line_items.csv`, in the bid intelligence agent's output format (`data/bid_lines.json`).

## Run it

```bash
pip install -r requirements.txt           # pdfplumber, reportlab (+ pytest, mcp)
python data/generate_spec_pack.py         # (re)creates data/: spec.pdf, 37 datasheets, 4 mill certificates
python demo.py                            # readable printout; saves output/spec_compliance_report.json
python demo.py --agent-inputs ../bid-intelligence-agent/output/agent_inputs.json
                                          # adds technical scope gaps to the negotiation agent's inputs
python -m pytest -q                       # 32 tests
python eval/evaluate.py                   # 3 scenarios + frozen parameter-name test
python -m spec_compliance_agent.mcp_server
```

## What it does (details in `ARCHITECTURE.md`)

1. **Spec into checkable rules.** Each clause table row becomes a rule: at least, at most, range with
   tolerance, grade "or better", yes/no, equals. Vague rows ("Reputed make") become "not checkable"
   for a human, never dropped.
2. **Read what was offered.** Datasheet tables (two layouts), mill test certificates (worst heat
   decides) and the bid line description as a second source. Datasheet names are matched to the
   spec's own parameter names by text similarity, domain synonyms and whether the units fit.
3. **Compare by code.** Unit conversion (MVA/kVA, h/min, V/kV); kW vs kVA only with a stated power
   factor; grade ordering (Fe500D satisfies Fe500, not the reverse). Status: complies / deviates /
   missing / not checkable, plus a conflict flag when the bid line and the datasheet disagree.
4. **Gaps and equivalents.** Critical deviations are **must fix**, priced as
   (compliant market rate - offered rate) x quantity. Minor ones go to a human to accept or reject.
   Catalogue products are checked against every requirement with the same comparator.

Shared rules: numbers come from code; every result cites the spec clause and the submittal page;
`verify_citation()` drops anything it can't find (demo: 168 checked, 0 rejected).

## Demo result

| Bidder | Must fix (priced) | Minor / review |
|---|---|---|
| A | I01 rebar: Fe500 not Fe500D, and one heat at 14.5% elongation: **Rs 62.64 lakh**; equivalents DS-TMT 500D (3 wk), ER-550D (4 wk) | none |
| B | I10 fire seal 90 min vs 120: **Rs 2.40 lakh**; equivalents ST-120, FS-240 | generator in kWe with no power factor (not checkable); no tray datasheet |
| C | none: all 34 checkable requirements comply ("2 h" fire rating converts to 120 min) | none |
| D | I07 UPS 400 kVA vs 500 (bid line says 500: conflict): **Rs 25.27 lakh**; equivalent FS-M500 (10 wk) | transformer impedance 7.2% vs 5.6 to 6.9% (minor) |

## Evaluation (`python eval/evaluate.py`)

| Scenario | What changes | Planted | Found | False alarms |
|---|---|---|---|---|
| main | the demo | 8 | 8 | 0 |
| swapped | deviations on other bidders (oil-filled transformer, aluminium cable, thin zinc, low TS/YS ratio, UPS conflict); other names and units; a kW + power factor generator that must convert and pass | 8 | 8 | 0 |
| clean | every submittal complies, in varied names and units | 0 | 0 | 0 |

**Read this honestly.** We wrote the deviations and the checks, so 100% on our own documents is
expected. The more useful number is the **frozen parameter-name test** (`eval/heldout_param_names.json`):
24 datasheet names the generator never uses, written **before** the matching vocabulary existed.

| | Before synonyms | After synonyms |
|---|---|---|
| dev (used to build the synonyms) | 6/12, 0 wrong | 11/12, 0 wrong |
| test (frozen, never tuned on) | 9/12, 0 wrong | **10/12, 0 wrong** |

The 2 test misses ("Core material", "Emission standard") were sent to a human, not matched wrongly.
Checking units is what keeps wrong matches at zero.

## The combined chain (agents 1 + 2 + 3 -> negotiation, `python run_award_desk.py` at the repo root)

With real values from all three agents, her negotiation agent ranks **A first by Rs 1 lakh**
(Rs 50.05 vs C's Rs 50.06 crore): the real cost to fix A's steel is Rs 62.6 lakh, not the Rs 72 lakh
placeholder. But A is collusion-flagged, so it is held and C, the best unflagged bid, is the
working winner. The A vs C gap is inside the simulation error (a statistical tie), and A's rebar
gap is must-fix, so the final call stays with a human. The demo says so rather than tuning the
data to make C win.

## Files

```
award_common/                  shared with the other agents (Evidence, verify_citation, Figure, money, PdfDoc)
spec_compliance_agent/
  requirements.py  step 1: spec tables -> rules
  params.py        step 2a: datasheet names -> spec parameters (similarity + synonyms + units)
  submittals.py    step 2b: datasheets, mill certificates (worst heat), bid line second source
  units.py         unit families; kW <-> kVA only with a power factor
  grades.py        Fe500D / E350 / M40 / OPC 53 / CPCB IV+ ordering
  compare.py       step 3: status per requirement, conflicts
  gaps.py          step 4: severity, pricing, equivalents
  agent.py         SpecComplianceAgent, tool_* functions, negotiation hand-off
  mcp_server.py
data/  generate_spec_pack.py + boq, market_prices, bid_lines.json, spec/, submittals/, product_catalogue.csv
eval/  evaluate.py, answer_key.json, heldout_param_names.json, scenario_swapped/, scenario_clean/, results.json
tests/test_spec_compliance.py
```

## MCP tools

| Tool | Returns |
|---|---|
| `extract_requirements(item_id)` | the item's rules, each citing the spec page |
| `check_submittal(bidder_id, item_id)` | status per requirement with both citations, conflicts, unmatched names, MTC heats |
| `price_gaps(bidder_id)` | must-fix gaps in rupees, minor deviations, review list |
| `find_equivalents(item_id)` | compliant catalogue products ranked by lead time, pass/fail per requirement |
| `spec_compliance_report()` | everything + the negotiation fields |

## Plugging into the negotiation agent

`demo.py --agent-inputs PATH` adds **technical** gaps in her exact format (`item_id`, `description`,
`cost_to_close_inr`, `source`, `confidence`). It replaces her "Spec-compliance agent (stub)" gaps,
keeps the bid intelligence agent's commercial gaps (missing items, GST, freight), and never adds a
second gap for the same item. Items not quoted at all are left to agent 1.

Our gaps carry `must_fix: true`. The negotiation agent treats them as conditions of award: still
costed, but a price cut alone can never win, every deal fixes them first, and the email lists them.

## Edge cases

| Case | What happens |
|---|---|
| No datasheet for an item | every requirement "missing"; ask the bidder |
| Parameter not stated | "missing" for that requirement |
| kW vs kVA, no power factor | "not checkable"; human |
| Bid line and datasheet disagree | "conflict"; judged on the worse source |
| One bad heat on the mill certificate | that heat decides (worst heat) |
| Vague requirement ("reputed make") | "not checkable", listed, not dropped |
| Datasheet name matches no requirement clearly | "unmatched", listed for a human |
| Spec page where headings and tables don't line up | requirements on that page go to a human |
| Offered rate already above the compliant market rate | cost 0, low confidence, bidder must supply compliant at its price |
| No compliant product in the catalogue | "no compliant equivalent in the catalogue"; never invents one |
| Item not quoted | skipped here (agent 1's commercial gap) |

## Models, cost and speed

No LLM is required. In production an LLM can propose rule fields for free-text clauses and labels for
unmatched names, but code still checks the value and unit appear in the clause, and the citation
check still applies. A full run (35 rules, 37 datasheets, 4 certificates) takes about 1 second.

**Standards note:** requirement values live in OUR synthetic spec. Where a clause names an Indian
Standard (IS 1786, IS 2062, IS 269, IS 7098), the values follow it as we understand it; verify them
against the standard before real use. The agent checks against the spec, never against numbers
typed into code.

## Built / Planned

| Built | Planned |
|---|---|
| Rules from spec tables with tolerance, grade ordering, yes/no, text equivalence | Rules from free-text clauses (LLM proposal + code check) |
| Datasheet reading in two layouts; MTC worst heat; bid line cross-check | OCR for scanned datasheets |
| Name matching with units; frozen held-out test | Bigger held-out set from real datasheets |
| Must-fix pricing, minor deviations, equivalents from catalogue | Equivalent lead time passed to the delivery risk agent automatically |
| MCP tools, 32 tests, 3-scenario evaluation | |
