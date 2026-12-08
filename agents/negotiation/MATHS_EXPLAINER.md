# The maths behind the negotiation agent (for the pitch)

All numbers below come from the full chain on the synthetic data centre tender
(`python run_award_desk.py` at the repo root, then `python demo.py` here). Suppliers are fictional.
₹1 crore = 100 lakh. Delay cost: ₹15 lakh per day (the data hall is pre-leased).

## The 20-second version

> "Most tools stop at *who wins*. We ask *how could the others win*, and how far each
> supplier can really move. We estimate each bidder's room three ways: what the goods cost,
> what auction theory says a rational bidder pads, and what this supplier has conceded before.
> Then, because our cost formula is a simple sum, the deal that flips the result is one line
> of algebra. Gaps that break the spec can't be bought off, and the AI never invents a number."

## Step 0. The number everything is compared on

```
risk-adjusted cost = quoted price + cost to fix scope gaps + P(late) × days late × cost per day of delay
```

Every part now comes from another agent:

- **Bidder B:** ₹49.24 cr + ₹76.26 lakh gaps (freight ₹73.86 lakh from the bid intelligence agent,
  plus the fire seal ₹2.40 lakh from the spec compliance agent) + 0.91 × 9.9 days × ₹15 lakh
  (₹1.35 cr, from the delivery risk agent) = **₹51.36 cr**.
- **A:** ₹48.65 cr + ₹1.08 cr gaps + 0.313 × 6.7 × ₹15 lakh = **₹50.05 cr**.
- **C:** ₹50.05 cr + 0 + 0.015 × 4.4 × ₹15 lakh = **₹50.06 cr**.

A is ahead by ₹1.29 lakh. Two things stop that from deciding anything:

- **A is collusion-flagged**, so the winner is the best bid *without* a flag: C. A is shown first
  but held, and no one is asked to beat it.
- **It's inside the simulation's error.** The delivery agent reports the standard error of each
  bidder's expected slip (std ÷ √runs). For two bidders the 95% band on the difference is

```
noise = 1.96 × √(se_A² + se_C²) × cost per day   ≈ ₹1.50 lakh here
```
  A ₹1.29 lakh gap is smaller, so the agent calls it a **statistical tie** rather than quoting it.

## Step 1. How much can a bidder drop? Three independent estimates

**a) Cost floor (economics).** Price each item at an estimated supply cost (market index minus the
usual margin), add the lowest margin a healthy supplier accepts, and sum. That's the walk-away price.

```
room = quote − Σ qty × estimated unit cost × (1 + minimum margin)
```
B: walk-away ≈ ₹48.49 cr, so room ≈ **₹75.6 lakh**. We never ask for more than this:
pushing a supplier below cost buys you corner-cutting, not savings.

**b) Sealed-bid auction (game theory).** In a sealed-bid tender where the lowest price wins, and
each supplier's cost lies somewhere between a low and a high value, the textbook equilibrium is:

```
bid = cost + (c_high − cost) / N        N = number of competitors
```
In words: *pad your cost by 1/N of the gap to the worst plausible cost*. More rivals, thinner
padding. Rearranged, we can read the padding straight off a bid:

```
padding = (c_high − bid) / (N − 1)
```
**Suspected colluders count as one competitor.** The bid intelligence agent flagged A and D (same
odd tray rate, D 2.5% above A on 8 of 9 lines, a shared director, turn-taking in past tenders), so
N = 3, not 4, and everyone's padding is bigger.
B: c_high ≈ ₹55.10 cr, so padding ≈ (55.10 − 49.24) / 2 ≈ **₹2.93 cr**. Confidence low: it's a model.

**c) History (statistics).** How much did this supplier drop after negotiation in past tenders?
Few data points are noisy, so we pull the average toward the market-wide average
(Bayesian-style shrinkage, k = 2):

```
estimate = (n × supplier average + 2 × market average) / (n + 2)
```
B: 4 past negotiations averaging 5.1%, market 3.0%, giving 4.4%, or **₹2.15 cr**.

**Blend.** Weight each estimate by its confidence (high 3, medium 2, low 1), then cap at the cost
floor. B's realistic room: **₹75.6 lakh (1.5%)**.

## Step 2. Break-even deals: one line of algebra per lever

Because risk-adjusted cost is a sum, each lever must cover the gap on its own. B is ₹1.29 cr behind
C and needs ₹1.30 cr to win by ₹1 lakh:

| Lever | Formula | B's answer | Realistic? |
|---|---|---|---|
| Price cut | cut = gap | ₹1.30 cr (2.6%) | **Not allowed**: B has a must-fix gap |
| Fix a scope gap free | wins if gap cost ≥ gap | freight ₹73.86 lakh, fire seal ₹2.40 lakh | Not enough alone |
| Delivery agent: air-freight the generator part | slip days saved × cost/day = 8.43 × ₹15 lakh | ₹1.26 cr | Just short alone |
| Delivery agent: dispatch generators 20 days earlier | 8.26 × ₹15 lakh | ₹1.24 cr | Just short alone |

The delivery levers come from the delivery risk agent, which only suggests levers that hit the real
cause (B's generators: port congestion, supplier slip) and re-runs its simulation to measure the days
saved. We re-value them at today's delay cost, so they move with the slider. Levers on the same item
overlap, so we use **one**, never the sum.

**Combined deal** (must-fix gaps first, then other gaps, then one delivery lever, then price within
the realistic room): fire seal (must fix, stated as a condition), include freight at no extra charge
(₹73.86 lakh), and **dispatch the generators 20 days earlier** (about ₹1.25 cr in the combined
deal). B then beats C by about **₹71.9 lakh with no price cut**. This is the email we draft.

## Step 2b. Must-fix gaps: a condition, not a discount

A wrong steel grade in a seismic zone can't be offset by a lower price. The spec compliance agent
marks critical gaps `must_fix`. They still count in the cost (A's Fe500 steel: ₹62.6 lakh to
close), but:

- a price cut alone can never make that bid win (`not_allowed`)
- every deal for that bidder starts by fixing them, even when fixing isn't needed to win
- the email lists them under "Conditions of award (these must be met whatever the price)"

## Step 3. The slider moment: where does the winner flip?

Split cost into a fixed part F (price + gaps) and a delay part (P(late) × days × X), where X is the
cost of one day's delay. C and A tie when:

```
X = (F_C − F_A) / (p_A·d_A − p_C·d_C)
  = (50.05 − 49.73) cr / (0.313 × 6.7 − 0.015 × 4.4) days
  = ₹31.8 lakh / 2.03 days ≈ ₹15.64 lakh per day
```
"At ₹15 lakh a day, A edges ahead, by less than the simulation error. If a day of delay really costs
more than ₹15.64 lakh, C ranks above A outright. The decision hinges on the one number only the buyer knows: what a day of slip really
costs." Try it: `python demo.py --delay-cost 1600000`.

## Step 4. What to ask the winner

The ask is the smaller of two numbers, and never more than the winner's realistic room:

```
threat  = how much the best unflagged rival's recommended deal beats the winner by
history = the drop this winner usually gives (own history blended with the market average)
ask     = min(threat, history, realistic room)
```

The winner is C (best unflagged bid). B's recommended deal (fire seal fixed, freight included,
generators dispatched 20 days earlier) would beat C by **₹71.9 lakh**. C usually gives about
₹1.24 cr (2 past negotiations at 1.9%, blended with the market's 3.0% to 2.5%). So the agent asks
C for **about ₹71.9 lakh (1.44%)** best-and-final: no more than the competition justifies, and no
more than C usually gives. A and D don't count as a threat: they are collusion-flagged and held.

## Why judges should trust it

- Every number carries its **source** and a **confidence** level, and estimates are labelled as estimates.
- Every input comes from an agent that cites its evidence (bid page, spec clause, datasheet page,
  simulation), not from a placeholder.
- Numbers come from Python, never from the LLM. If an LLM polish changes any number, it's thrown away.
- Emails never reveal rivals' names or prices, and a human approves every email.
- Deals for suspected colluders are **withheld**; the wording is "signs of coordination", never an accusation.
- Must-fix gaps are conditions of award, not bargaining chips.
- 35 automated tests cover the maths and every edge case, plus end-to-end tests of the full chain.

## Honest limits (say them before the judges do)

- The auction model assumes independent, uniformly spread costs; real markets are messier, so it gets low confidence.
- Cost estimates come from a synthetic benchmark; production would use a public price index.
- Delivery commitments only count if they're enforceable, so the email asks for liquidated damages.
- A and C sit inside the simulation's error band. The agent says "statistical tie" and hands the
  decision to a person instead of pretending the gap means something.
