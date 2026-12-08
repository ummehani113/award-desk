# Award Desk: bid intelligence agent

Part of **Award Desk** (Kaya AI Grand Challenge Ed. 2, Track 03). This agent reads the bid PDFs and
answers: **what did each bidder really offer, on the same basis, what should it cost, and do any
bids look coordinated?**

> "A looks cheapest at Rs 48.65 crore, but it excludes fire sealing (p.9) and its steel is under a
> price-variation clause. B's freight is ex-works, hidden in a footnote on page 7: Rs 73.9 lakh more.
> D's offer expires in 15 days. And D is 2.5% above A on 8 of 9 lines (chance: p = 0.00001), shares
> A's odd tray rate, typo, PDF author and a director. A flag, not an accusation."

All data is **synthetic**; suppliers and people are fictional. The demo bids reproduce the
negotiation agent's `bids_line_items.csv` exactly, so every agent tells the same story.

## Run it

```bash
pip install -r requirements.txt            # pdfplumber, reportlab, networkx, scipy (+ pytest, mcp)
python data/generate_tender_pack.py        # (re)creates data/ incl. the 4 bid PDFs
python demo.py                             # readable printout; saves output/bid_intelligence_report.json
python demo.py --agent-inputs ../negotiation-agent/data/agent_inputs.json
                                           # also writes output/agent_inputs.json for the negotiation agent
python -m pytest -q                        # 38 tests
python eval/evaluate.py                    # planted traps on 3 scenarios + unseen clause wordings
python -m bid_intelligence_agent.mcp_server
```

## What it does (details and maths in `ARCHITECTURE.md`)

1. **Read every bid into line items.** pdfplumber tables; columns found by keywords (headers differ
   per bidder); Indian number formats parsed by code; units normalised (MT, Rmt, Nos, per metre vs
   per km); each line matched to the BOQ; qty x rate and the stated total checked. Every line cites
   its page.
2. **Commercial terms.** Every page is read, footnotes included. Each clause gets one label from a
   fixed list (GST, freight, validity, price variation, exclusion ...). Contradictions inside one
   bid are flagged. Then each bid is **leveled as a range** (low / expected / high): missing items
   priced from other bids, GST and freight terms, price-variation clauses.
3. **Should-cost.** Each rate vs the market benchmark and vs the other bids; abnormally low lines
   are flagged (they often mean a wrong product or missing scope).
4. **Collusion screen + pre-qualification.** Evidence from bids (identical odd rates, constant price
   ratio with a chance test, shared typo, PDF metadata), registry (director, address, phone) and
   history (rotation). Flagged only with a score of 4+ from 2+ families. Licence and turnover checks.

**Shared rules:** numbers come from code; the optional LLM may only choose a BOQ id or a clause label
from a fixed list; every finding carries `Evidence(doc, page, quote)` and is dropped if
`verify_citation()` cannot find the quote on that page.

## Demo result

| Bidder | Quoted | Leveled (expected) | Findings |
|---|---|---|---|
| A | Rs 48.65 cr | Rs 49.11 cr (high 49.82) | Excludes fire sealing (p.9), Rs 45.6 lakh; steel price variation (high end +Rs 71 lakh); collusion flag with D |
| B | Rs 49.24 cr | Rs 49.98 cr | Freight ex-works in a footnote (p.7), about Rs 73.9 lakh |
| C | Rs 50.05 cr | Rs 50.05 cr | Line amount for I08 misprinted (6,27,20,000 vs 6,72,00,000); computed value used, flagged |
| D | Rs 49.84 cr | Rs 50.29 cr | Fire sealing silently missing; offer valid only 15 days; collusion flag with A |

Citations: 60 checked, 0 rejected. Fed into the negotiation agent (with the delivery risk agent's
values), the ranking is C, A, D, B; A and D's deals are held for the collusion review.

## Evaluation (`python eval/evaluate.py`)

| Scenario | What changes | Planted | Found | False alarms |
|---|---|---|---|---|
| main | the demo | 8 | 8 | 0 |
| swapped | traps on other bidders, reworded clauses, other table layouts, per-metre cable, abnormally low line, expired licence | 11 | 11 | 0 |
| clean | honest bids, no traps | 0 | 0 | 0 |

**Read this honestly.** The same team wrote the traps and the rules, so 100% on our own data is
expected and proves little. The more useful test is **clause wordings the generator never uses**
(`eval/heldout_clauses.json`): before improving the rules they scored **2/12 (dev) and 5/12
(test)**, with most misses safely sent to a human and 1 wrong label each. The rules were then
improved using the dev set only; the frozen test set now scores 12/12. Real bids will still
contain wordings we have not seen: those land in "unclassified, human review", never in a guess.

**Note on the shared demo data:** in `bids_line_items.csv` every bidder prices almost every line at
the same % of market (A at ~93% everywhere). Real bids vary line by line. Because of this, B and C
also show a weak lockstep pattern (p = 0.0007); they are NOT flagged because that is bid evidence
only, and a flag needs two families. Adding line-by-line noise to the shared generator would make
the demo more realistic.

## Files

```
award_common/                 shared by all agents
  evidence.py   Evidence, verify_citation, CitationLog
  money.py      parse_inr (Indian formats, lakh / crore), fmt_inr, fmt_indian
  pdfdoc.py     PdfDoc: page texts, tables, metadata
  schemas.py    Figure (same as the other agents)
bid_intelligence_agent/
  extract.py      step 1: tables, columns, units, BOQ matching, arithmetic, stated total
  terms.py        step 2a: clauses on every page, fixed labels, validity days, contradictions
  level.py        step 2b: low / expected / high, commercial scope gaps
  should_cost.py  step 3: vs market, vs peers
  collusion.py    step 4a: evidence families, chance test, graph groups
  prequal.py      step 4b: licence, turnover
  agent.py        BidIntelligenceAgent, tool_* functions, negotiation hand-off
  mcp_server.py
data/
  generate_tender_pack.py   main / swapped / clean scenarios + answer keys
  tender.json, boq.csv, market_prices.csv, past_tenders.csv, supplier_registry.csv, bids/Bid_*.pdf
eval/
  evaluate.py, answer_key.json, heldout_clauses.json, scenario_swapped/, scenario_clean/, results.json
tests/test_bid_intelligence.py
```

## MCP tools

| Tool | Returns |
|---|---|
| `extract_bid(bidder_id)` | line items with page cites, unit conversions, arithmetic checks, missing items, totals |
| `level_bids()` | low / expected / high per bid with each adjustment cited |
| `should_cost(item_id)` | benchmark and each bid's rate vs market and vs peers |
| `collusion_screen()` | flagged pairs and groups, every signal with evidence |
| `prequalify(bidder_id)` | licence and turnover checks, registry row cited |
| `bid_intelligence_report()` | everything + the negotiation fields |

## Plugging into the negotiation agent

`demo.py --agent-inputs PATH` fills `quoted_total_inr`, `line_items`, `collusion_group`,
`collusion_note`, `prequal_passed` and the **commercial** `scope_gaps` (missing items, GST, freight).
Technical gaps (A's Fe500 instead of Fe500D) belong to the spec compliance agent; any existing gap
for another item is kept, and a stub gap for an item this agent covers is replaced, so nothing is
counted twice. In the combined repo, `run_award_desk.py` also passes this agent's extracted bid
lines to the spec compliance agent.

## Edge cases

| Case | What happens |
|---|---|
| Scanned PDF (no text) | Not ranked and not handed to negotiation (it would look like a Rs 0 bid); human review |
| Line matches no BOQ item, or BOQ ref and text disagree | "unmapped", confidence low, human review |
| Printed amount != qty x rate | Both numbers shown; computed value used; flagged |
| Stated total != sum of lines | Flagged with both numbers |
| Unit can't be converted | Flagged; not silently converted |
| Bid contradicts itself (firm vs price variation) | Costlier reading used for the range; flagged |
| Clause no rule understands, or "subject to ..." | Listed for a human, never dropped |
| GST / freight basis not stated | Added to the high end only; confirm with bidder |
| Fewer than 2 other bids to price a missing item | Market benchmark, low confidence |
| Similar bids explained by chance | No constant-ratio signal (binomial test) |
| Supplier not in registry | Pre-qualification unknown, human review |

## Models, cost and speed

No LLM is required: rules + pdfplumber. An optional LLM (any callable, e.g. a local Ollama model) can
choose a BOQ id among the top 3 for ambiguous lines and label unclassified clauses, only from fixed
lists. A full run on 4 bids takes about 1 second and costs nothing.

## Built / Planned

| Built | Planned |
|---|---|
| Table reading, column keywords, Indian numbers, unit conversion, BOQ matching | OCR for scanned bids |
| Arithmetic and stated-total checks | Unbalanced-bid check using the delivery agent's need-by dates |
| Clause labels on every page, validity from days or a date, contradictions | Larger held-out clause set from real tender documents |
| Low / expected / high leveling with cited adjustments | Real benchmark feed (CPWD DSR for civil items, by edition) |
| Collusion screen with chance test and 2-family rule; prequal | |
| MCP tools, 38 tests, 3-scenario evaluation, held-out clause test | |
