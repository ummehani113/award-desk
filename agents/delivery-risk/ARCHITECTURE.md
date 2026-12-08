# How the delivery risk agent works (for the pitch)

All numbers below come from the synthetic data centre tender (`python demo.py`). Suppliers are
fictional. Rs 1 crore = 100 lakh. "Day 0" is the project start, 4 Jan 2027; the POs go out on
14 Dec 2026.

## The 20-second version

> "Most tools ask *is this supplier late?* We ask *does the lateness reach something that
> matters, and why?* We learn each supplier's record from its past orders, keeping port and
> weather delays off its name. We simulate every delivery 10,000 times, stage by stage, with
> risks that depend on the route and the month. Then we replay the project schedule in every run,
> so a late item with spare time costs nothing and a slightly late item on the critical path
> costs real money. The AI never invents a number."

## Step 1. Reliability: how often is this supplier late, and by how much?

**a) Tag the remarks first.** Goods-received records have messy remarks. Keyword rules give each
one a label: `supplier`, `external:RFxx` (port, customs, fog, rain), `unknown` or `none`.
"held at JNPT, berth congestion" becomes `external:RF01` and is **not** counted against the
supplier: step 2 already adds port risk from the risk table, so counting it here too would count
the same delay twice. An optional LLM may label what the rules miss, but only from that fixed list.

**b) On-time rate, with shrinkage.** Each level starts from the level above it:

```
industry           80% on time, worth 10 orders           (synthetic prior)
supplier           a = 0.80 x 10 + on-time orders,  b = 0.20 x 10 + late orders
supplier x season  starts from the supplier's rate, worth 3 orders
season x group     starts from the season's rate, worth 3 orders
score = a / (a + b),   90% range from the Beta(a, b) distribution
recent orders weigh more:  weight = 0.5 ^ (age in months / 12)
```

A: 60 orders give 77% overall (range 64% to 89%). But Jan-Mar steel orders give **44%**, with
slips of about 8 days, against 77% and 4 days for the rest of the year. Nobody told the agent
about the year-end mill queue; the history shows it.

**c) Slip size.** The log of the supplier's own late days, averaged with the parent level
(worth 3 orders), gives a lognormal distribution of "how late, when late".

**Cold start.** New supplier E has no orders: 80% with a 90% range of 57% to 96%. The wide range
is the honest answer, and step 2 uses it automatically.

## Step 2. Arrival simulation: 10,000 deliveries per item

```
promised arrival   = PO date + quoted lead time                     (bid_lead_times.csv)
production ends    = promised arrival - normal days of later stages
                     + supplier slip:  r ~ Beta(a, b) for that season and group (fresh each run)
                                       late if a random number > r; size ~ lognormal (step 1c)
each later stage   + base days x noise (triangular 0.9 / 1.0 / 1.3)
                     + each risk factor matching the stage, its tag AND the month the shipment
                       reaches the stage: with its probability, a delay (min / typical / max)
```

With no delays, every item arrives exactly on its promised date. Drawing r fresh in each run
means thin history spreads the arrival dates wider, with no extra rule.

**B's generators (I06):** quoted 21 weeks, promised 10 May; needed by 11 May. Route: sea 18 days
-> JNPT port 3 -> customs 4 -> road 1. The ship reaches JNPT in late April, inside the Jan-May
congestion window (45% chance, 4 / 8 / 15 days), plus a 25% customs hold. Simulated: P50 arrival
19 May, P80 25 May, late in 92% of runs.

**D's trays (I09):** quoted 8 weeks from Ludhiana; the truck runs in early February, so the fog
factor (Dec-Feb, 60%, 1 / 3 / 7 days) fires. Late in 60% of runs. The monsoon factor never fires
for any of this, because no shipment travels in June to September.

**Optimistic quotes.** B's UPS at 8 weeks is below the normal 10 to 18 weeks
(`lead_time_norms.csv`), so it is flagged.

## Step 3. Project impact: does it matter?

CPM on `schedule.csv` (13 activities): planned finish **28 Jun 2027**. Critical path:
mobilisation -> foundations -> frame -> roof -> enclosure -> generators / cabling -> sealing ->
commissioning. Need-by = first activity's early start minus 3 days of site handling.

| Item | Need-by | Spare time |
|---|---|---|
| Rebar I01 | 11 Jan 2027 | 0 days |
| Generators I06 | 11 May 2027 | 0 days |
| Cable trays I09 | 10 Feb 2027 | **70 days** |

Then, in **every run**, the schedule is replayed with one extra rule:

```
start(activity) = max( planned start, finish of every predecessor,
                       arrival of every material it needs + 3 handling days )
project slip    = new finish of "data hall ready" - 28 Jun 2027
```

This is better than "days late minus float" for each item on its own: two late items that share
the same spare time would otherwise each use it up, and the spare time would be counted twice.

**Finding the cause.** In each late run, the agent walks back from the final milestone through
whatever set each start date, until it reaches the material that held things up. That material's
recorded causes (step 2) split the slip days:

```
B, generators: port congestion 41%, supplier slip 27%, normal transit variation 16%, customs 15%
```

**Verdicts per item:**
- A's rebar: late 32%, delays the project 30% -> **critical**
- B's generators: late 92%, delays the project 88% -> **critical**
- D's trays: late 60%, delays the project **0%** -> **late but harmless**

**Outputs for the negotiation agent:** `p_late` (B 0.91), `days_late_if_late` (B 9.9),
`delay_driver`, `reliability_score` (B 0.64), with sources.

## Step 4. Actions and honesty checks

Levers are matched to the cause:

| Cause | Lever | Example |
|---|---|---|
| Supplier slip | Order earlier (smallest advance, by binary search, that cuts the item's chance of delaying the project to 5% or less) | A: 3 days earlier moves rebar production out of Jan-Mar (44% on time) into the rest of the year (77%). Saves 2.0 slip days, net **Rs 29.7 lakh** |
| Port / customs | Air-freight (sea + port replaced by a 4-day air leg; production date unchanged) | B: saves 8.5 slip days; after its Rs 45 lakh cost, net **Rs 82.6 lakh** |
| Road weather | Road to rail | Not needed here |
| Late but harmless | Nothing | D's trays: "No action needed: 70 days of spare time" |

```
value of an action = (expected slip days before - after) x Rs 15 lakh - action cost
```

Each lever is re-simulated with the **same random numbers**, so the difference comes from the
lever, not from luck.

**Sensitivity.** Every risk factor's probability is halved and doubled. If the order of bidders
by expected slip flips (gap above a quarter of a day), those bidders get low confidence and the
report names the factor. In the demo the ranking is stable.

**Simulation error.** Every P(late) carries its margin (+/- 1.96 standard errors; under 1
percentage point at 10,000 runs).

## Why judges should trust it

- Every number has a **source** and a **confidence**; estimates are labelled as estimates.
- Numbers come from Python. The optional LLM only picks a label from a fixed list.
- **20/20 story checks** pass on the demo **and** on a second scenario with the stories swapped
  between suppliers. The agent was never told the stories.
- We publish the weakness too: with thin history (11 Jan-Mar steel orders for A), shrinkage makes
  the agent under-estimate A's risk (0.31 vs a true 0.48). The 90% range shows that uncertainty.
- Edge cases go to a human: no history, missing route, item not in the schedule, a loop in the
  schedule, a ranking that depends on one assumption.
