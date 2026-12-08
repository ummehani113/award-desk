# Award Desk

**The lowest quote is not the lowest cost.**

Four specialist agents that Amber can call to award a construction package: read the bids, check
them against the spec, predict delivery risk, and negotiate. Built for the **Kaya AI Grand Challenge
Ed. 2, Track 03 (Vertical Agents)**.

**Demo video:** *https://youtu.be/VHMC-9SiPcU*

## The problem

A company is building a 10 MW data centre at Mahape, Navi Mumbai. One materials package (steel
bars, diesel generators, UPS systems, cables, fire sealing) is worth ₹50 crore. Four suppliers bid.

The usual rule is to award the lowest quote. But a quote hides what it leaves out: freight that isn't
included, a product that doesn't meet the spec, a delivery that will probably be late (every day of
delay costs this project ₹15 lakh), and sometimes bidders who aren't really competing. A tender
committee checks this by hand, over days, and still misses things.

Award Desk asks a different question:

> Not "which bid is cheapest?" but **"which bid can I actually award, and what will it really cost me?"**

## The core idea: real cost

Every bid is ranked by one number, in rupees:

```
real cost = quoted price
          + cost to close every gap        (missing scope, must-fix spec failures)
          + expected cost of delay         (P(late) × days late × cost per day of delay)
```

Each term comes from a different agent, and each carries its source and a confidence. Example: B quotes
₹49.24 crore, but freight is extra (+₹73.86 lakh), its fire seal fails the spec (+₹2.40 lakh to fix)
and it is about 90% likely to delay the project (+₹1.35 crore). **B's real cost is ₹51.36 crore.**

Most tools stop at "who wins". Award Desk also asks **"how could the others win?"**, and turns the
answer into the best-and-final ask for the winner.

## What happened in the demo tender

> A looks cheapest at ₹48.65 crore. Award Desk finds it excludes fire sealing (bid p.9), quotes Fe500
> steel where the spec needs Fe500D (must fix, ₹62.6 lakh), and is priced in lockstep with D (2.5%
> apart on 8 of 9 lines, a shared director, turn-taking in past tenders). B's freight is extra,
> hidden in a footnote, and its imported generator engine makes the project about 90% likely to slip.
> After all of that, A edges C by less than the simulation's own error, and A is held for the
> collusion review: **C is the working winner, a human decides on A.** B can still win, with no
> price cut, by dispatching its generators 20 days earlier.

All data is **synthetic** and every supplier is fictional. Every number comes from code, with a
source and a confidence. No LLM is needed to run any of it.

## Run it

```bash
pip install -r requirements.txt
python run_award_desk.py            # all four agents in order, about 3 seconds; writes output/ only
python run_award_desk.py --refresh-negotiation-data   # also update agents/negotiation/data/agent_inputs.json
python run_award_desk.py --llm ollama   # optional local AI for messy text (see "Where AI is used")
python -m pytest                    # 143 tests: every agent + end-to-end chain + the AI safety checks
python -m streamlit run gui/app.py  # the buyer's app: upload, review, award, ask, company data (see gui/README.md)
python -m pytest gui/test_gui.py    # 11 GUI tests
python award_desk_mcp.py            # one MCP server: run_award_desk + each agent's main tool
```

Each agent also runs on its own: `cd agents/<name> && python demo.py`, with its own README,
`ARCHITECTURE.md`, MCP server and `eval/evaluate.py`.

## Where AI is used

AI understands the words, code does the maths, and a human makes the final call.

- **The front door (MCP):** the buyer asks an AI assistant (Claude Desktop, Cursor, any MCP client)
  "who should win, and why?". The assistant calls the agents' MCP tools and explains their answers.
  The numbers it explains come from the tools, with evidence.
- **Messy text inside the agents (optional, `--llm ollama`):** a local model labels delivery remarks
  the keyword rules miss (only remarks that actually give a reason: "delayed" or "see mail" stays
  unknown and counts against the supplier, because a model could only guess), breaks ties when a bid line matches 2-3 BOQ items equally well, labels
  odd terms clauses, and rewords the email drafts.
- **Every AI answer is checked by code.** A label must come from the fixed list; a BOQ choice must
  be one of the top 3; a reworded email must contain exactly the same numbers. Anything else is
  thrown away and the rule-based answer is kept. If the model is down, the run still completes.
  `tests/test_llm.py` runs a "lying" AI through the whole chain and checks no number changes.
- **Local only, on purpose.** Bids, prices and supplier names are confidential, so there is no
  cloud AI option: the model runs on the buyer's own machine through Ollama, and nothing leaves it.

Setup: install Ollama, run `ollama pull llama3.2`, then `python run_award_desk.py --llm ollama`
(other models: `OLLAMA_MODEL=qwen2.5:7b`). For the MCP server, set `AWARD_DESK_LLM=ollama` in its env.
The run prints how many AI calls were made, which remarks the AI labelled, and how many emails were
reworded or kept as template. AI never writes a number; a label it picks can shift a reliability
estimate, so every label is listed in the report.

## The pipeline

```
bid PDFs ──> 1 Bid intelligence ──> line items ──> 2 Spec compliance <── spec + datasheets + mill certs
                  │ commercial gaps,                    │ technical gaps (must fix),
                  │ collusion, prequal                  │ equivalents
                  ▼                                     ▼
history, routes ──> 3 Delivery risk ──> P(late), days late, driver ──> 4 Negotiation ──> ranking, deals,
schedule                                                                                 emails, conditions
```

| Agent | Job | How (one line) | Evaluation |
|---|---|---|---|
| 1 Bid intelligence | What did each bidder really offer, on one basis? | Reads bid PDFs (tables, footnotes), levels as a low/expected/high range, collusion screen with a chance test | 19/19 planted traps, 0 false alarms; unseen clause wordings 5/12 → 12/12 after a dev/test split |
| 2 Spec compliance | Does each product meet the spec? | Spec tables → rules; datasheets and mill certificates compared by code with units and grade ordering | 16/16 planted deviations, 0 false alarms; frozen unseen names 10/12, **0 wrong** |
| 3 Delivery risk | Will it arrive, and does lateness matter? | Bayesian reliability by season, 10,000-run stage-by-stage simulation, schedule replayed in every run (CPM) | 20/20 hidden stories found, including a swapped scenario; Brier scores reported, with one known weak spot |
| 4 Negotiation | How could each bid win, and what should we ask? | Risk-adjusted cost, room from cost floor + auction theory + history, break-even deals using the delivery agent's levers, email drafts | 35 tests on fixed inputs |

## Demo result (`python run_award_desk.py`)

| Rank | Bidder | Risk-adjusted | What the agents found |
|---|---|---|---|
| 1 | A | ₹50.05 cr | Excludes fire sealing; **must fix** steel grade and elongation; collusion flag with D → **held**, not the winner |
| 2 | **C (winner)** | ₹50.06 cr | Best bid without a flag. Fully compliant; 1% delivery risk. Best-and-final email asks ~₹71.9 lakh off and confirms a misprinted line (I08) |
| 3 | D | ₹50.56 cr | Fire sealing missing; **must fix** 400 kVA UPS (bid line said 500); 15-day validity; collusion flag → held |
| 4 | B | ₹51.36 cr | Freight extra (footnote p.7); **must fix** 90-minute fire seal; about 90% chance of a ~10-day slip. Email: include freight + dispatch generators 20 days earlier (no price cut), seal as a condition, and state the generator's power factor |

Status: `needs_human_review`. A ranks above C but is held for the collusion review, so C is the working
winner and nobody is asked to beat a suspect bid. A and C are also a **statistical tie**: their ₹1.3
lakh gap is inside the delivery simulation's ±₹1.5 lakh error (fixed seed 42, 10,000 runs).

228 citations checked across bid PDFs, the spec and datasheets: **0 rejected**.

## Track 03 requirements

| Requirement | How Award Desk meets it |
|---|---|
| Callable by another agent | Every agent is an MCP server; `award_desk_mcp.py` adds `run_award_desk` |
| Structured input and output | JSON in and out; one shared `Figure(value, unit, source, confidence, is_estimate)` and one `agent_inputs.json` contract |
| Sources for every answer | `Evidence(doc, page, quote)` on every finding; `verify_citation()` drops any quote not found on its page |
| Confidence, hand off when unsure | Confidence on every number; anything unreadable, ambiguous, vague, contradictory or flagged goes to `needs_human_review` with the reason |
| Never make things up | Numbers come from code; makes and suppliers are labelled fictional; equivalents only from the catalogue; the optional local AI may only pick from fixed lists, and code checks every answer |
| No built-in answers | Each agent is evaluated on a second scenario with the problems moved to other bidders and the wording, layouts and units changed, plus a clean scenario |
| Easy to run | One command; READMEs per agent; about 3 seconds for the whole chain |
| Models, cost, time | No AI model required. Optional local model via Ollama (`llama3.2` by default). Cost ₹0 per run; about 3 seconds on a laptop without AI |
| Shared data formats | Agent 1's line items feed agent 2; all agents write the negotiation agent's `agent_inputs.json` fields |
| Private deployment | Runs fully offline. The optional AI is local only (Ollama): no cloud AI, so tender data never leaves the machine |

## The buyer's app (`gui/`)

A Streamlit app runs the same agents for a buyer, in three steps:

1. **Upload:** the bid PDFs (or "Load sample bids") and the cost of one day of delay, then Run.
2. **Review:** every decision the agents leave to a person, one row each, with the evidence one click
   away: keep a collusion flag on hold or clear it, require a spec fix or waive it, ask a question in
   the email or not. Misread rates can be corrected here.
3. **Award:** the ranking by real cost, the statistical-tie check, a delay-cost slider with the
   computed tipping points, the email drafts to approve, and "Award and save" to company history.

Plus **Ask** (questions answered from the award's own figures; a local model can phrase them, and
code checks every number) and **Company data** (the records each agent reads). See `gui/README.md`.

## Methods

| Agent | Methods |
|---|---|
| 1 Bid intelligence | PDF table extraction, fuzzy matching to the BOQ, arithmetic checks, binomial chance test for lockstep pricing, graph of shared links (networkx), should-cost vs market and peers |
| 2 Spec compliance | Spec tables to rules (at least, at most, range with tolerance, grade order), unit conversion, worst-heat reading of mill certificates |
| 3 Delivery risk | Bayesian (Beta) reliability with recency weighting, 10,000-run Monte Carlo, Critical Path Method replay in every run |
| 4 Negotiation | Risk-adjusted cost, statistical tie test, break-even analysis, auction theory (bid shading, colluders counted as one), history-based concessions |

## Tech stack

Python 3, pdfplumber, NumPy, SciPy, networkx, ReportLab (synthetic tender pack), MCP (Model Context
Protocol) servers, Streamlit and pandas (app), pytest. Optional: Ollama for a local model.

## What's built and what's next

| Part | Status |
|---|---|
| Agent 1: levelling, missing scope, misprints, collusion screen, pre-qualification | Built |
| Agent 2: spec rules, datasheets and mill certificates, must-fix gaps priced, equivalents | Built |
| Agent 3: reliability, Monte Carlo with critical-path replay, causes, tested levers | Built |
| Agent 4: real-cost ranking, tie test, break-even, rival deals, best-and-final emails | Built |
| MCP servers, buyer's app, local AI layer with code checks | Built |
| Safe intake: file type, macros, unsafe links, supplier GSTIN and PAN checks | Designed, next |
| Bids in Excel and email; GST and FX in the cost; split awards across independent suppliers | Designed, next |
| Rules from prose specs; evidence ranked by strength; priced fix routes; clarification letters | Designed, next |
| P90 arrival dates; suppliers that fail together; the buyer's own delay-cost curve | Designed, next |
| Walk-away price, packages on payment terms and penalties, multi-round sealed offers | Designed, next |
| Agent 5, Disruption Watch: weather, strikes, ports, FX, metal prices and duties as shocks | Designed, next |

Built parts run in this repo. "Designed, next" parts are written up in our five-agent architecture
and were left out of this build only for time.

## Honest limits

- **Synthetic data.** The same team wrote the planted problems and the checks, so perfect scores on
  our own scenarios prove little. That's why each agent reports a held-out test (unseen clause
  wordings, unseen datasheet names) or a swapped scenario, with before/after numbers.
- **Known weak spot:** with thin history, the delivery agent under-estimates A's risk (0.31 vs a
  true 0.48). The 90% range shows it, and the README says so.
- **The optional local AI** is tested with a fake Ollama server and with fake "good" and "lying"
  models in CI, and has had one real run with `llama3.2`. That run is where we caught it guessing
  causes for remarks like "delayed"; such remarks now never reach the model. Everything works without it.
- **A and C are a statistical tie.** The agent says so and reports the error band instead of
  pretending the ₹1.3 lakh gap is meaningful. The seed is fixed, so the demo gives the same numbers
  every run.

## Repo layout

```
run_award_desk.py      the full chain
award_desk_mcp.py      one MCP server for the whole desk
award_common/          shared by all four agents: Evidence, verify_citation, Figure, Indian money parsing and
                       formatting, PDF reader, optional local model (llm.py)
agents/
  bid-intelligence/    agent 1 (+ tender pack generator: bid PDFs, registry, past tenders)
  spec-compliance/     agent 2 (+ spec, datasheets, mill certificates, catalogue)
  delivery-risk/       agent 3 (+ delivery history, routes, risk factors, schedule)
  negotiation/         agent 4
gui/                   the buyer's app (Streamlit)
tests/test_chain.py    end-to-end tests of the hand-offs
tests/test_llm.py      the local AI's safety checks (a "lying" model changes no number)
output/                written by run_award_desk.py (award_desk_report.json, negotiation_data/)
```

In production the same code would read the buyer's ERP and goods-received records, real bid and
datasheet PDFs, the project schedule (Primavera / MS Project export), public price indices, MCA
company data and GeM / CPPP award history.
