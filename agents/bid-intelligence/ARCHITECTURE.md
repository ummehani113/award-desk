# How the bid intelligence agent works (for the pitch)

All numbers come from the synthetic data centre tender (`python demo.py`). Suppliers are fictional.
Rs 1 crore = 100 lakh.

## The 20-second version

> "Bids never cover the same thing. We read every page of every bid, footnotes included, put each
> one on the same basis as a range, and check every rate against the market and the other bids.
> Then we look for bids that move together, and only raise a flag when the evidence comes from two
> independent places. Every finding points to a page, and a citation we can't find on that page is
> thrown away. The AI never invents a number."

## The one rule under everything: evidence or nothing

Every finding carries `Evidence(doc, page, quote)`. Before it is accepted, `verify_citation()`
checks the quote is really on that page (spaces and case ignored). If not, the finding is dropped
and counted. Demo: **60 citations checked, 0 rejected.**

## Step 1. Read every bid into line items

**Find the price tables.** Bidders use different headers ("Rate (Rs)", "Unit Rate INR", "Rate"), so
columns are found by keywords: a table counts if it has a description, a quantity and a rate.

**Numbers by code.** "1,23,45,678.50", "Rs 4.5 lakh", "2.1 crore" are parsed; a badly grouped number
such as "12,3456" returns nothing rather than a guess.

**Units.** MT = tonne, Rmt = m, Nos = unit, Cum = m3. If a bid quotes cable per metre
(25,000 m at Rs 2,652.16) and the BOQ is per km, it becomes 25 km at Rs 26,52,160.

**Match to the BOQ.**

```
similarity = 0.6 x sequence match (sorted words) + 0.4 x shared-word share
accept if similarity >= 0.75, or >= 0.55 and at least 0.15 ahead of the next item
a different, non-convertible unit halves the score
```

A BOQ reference column is used when present, but only if the description agrees. Otherwise the
line is "unmapped" (an optional LLM may pick among the top 3 BOQ ids, nothing else).

**Arithmetic.** qty x rate must equal the printed amount, and the lines must add up to the cover
page total. C prints Rs 6,27,20,000 for 25 km at Rs 26,88,000 (should be Rs 6,72,00,000). The agent
shows both, uses the computed value, and asks for confirmation. It never silently fixes a bid.

## Step 2. Terms, then one basis for every bid

**Every page is read.** Table rows are removed, the rest is split into clauses (numbering, bullets,
sentence ends; wrapped lines joined) and labelled from a fixed list. B's freight term is not on its
terms page at all: it is a footnote under the price table on page 7.

**Contradictions are flagged, not resolved by guessing.** A bid that says "firm prices" and also
"subject to price variation" uses the costlier reading in the range and goes to a human.

**Leveling as a range:**

```
expected = quoted + missing items at the median of other bids' rates x BOQ qty
                  + GST x assumed rate (if quoted extra)        + freight estimate (if ex-works)
low      = same, missing items at the lowest other rate,  freight x 0.5
high     = same, missing items at the highest other rate, freight x 1.5,
           + escalation band on items under a price-variation clause
           + GST / freight if the bid doesn't say either way
```

GST rate, freight % and escalation band are **stated assumptions** in `tender.json`, labelled low
confidence. A: Rs 48.65 crore quoted; fire sealing excluded "from our scope" (p.9), priced at the
median of B and C (Rs 11,400 x 400 sets = Rs 45.6 lakh); steel under price variation adds up to
Rs 71 lakh to the high end only. Result: Rs 49.11 / 49.11 / 49.82 crore.

## Step 3. Should-cost

```
vs market = rate / benchmark rate          flag below 0.85 (abnormally low) or above 1.15
vs peers  = rate / median of other bids    flag outside 0.80 to 1.20
```

An abnormally low line usually means a cheaper product or missing scope, which is why it is a risk,
not a bargain. The benchmark is the same file the negotiation agent's cost floor uses.

## Step 4. Collusion screen and pre-qualification

**Three families of evidence:**

| Family | Signals |
|---|---|
| Bids | identical ODD rate on the same item (Rs 1,387.50; round numbers ignored); constant price ratio; same rare word ("cabel"); same PDF author and software |
| Registry | shared director, registered address or phone |
| History | they take turns winning past tenders and the loser is always the same % above |

**The constant-ratio test has a chance check.** For a pair, take r = log(rate_B / rate_A) on each
common item. A line "matches" if it is within 0.3% of the pair's median ratio.

```
s  = typical spread of r across all pairs in this tender (median of the pairs' std devs)
p1 = chance one line matches under independent pricing = 2 x 0.003 / (s x sqrt(2 pi))
p  = P(at least m of k lines match) from the binomial distribution; a signal only if p < 0.001
```

D vs A: 8 of 9 lines at +2.5%, p = 0.000014. On the clean scenario, no pair comes close.

**Flag rule:** weighted score >= 4 **and** evidence from at least 2 families. A-D: odd rate, ratio,
typo, metadata (bids) + shared director (registry) + rotation (history) = score 11, 3 families. B-C
in the demo data shows a weak lockstep (p = 0.0007), but it is bid evidence only, so no flag.

Flagged pairs become groups (graph connected components). The negotiation agent counts a group as
one competitor and holds its deals until a human clears it.

**Pre-qualification:** licence valid on the bid date and turnover above the tender minimum, each
citing the registry row. A supplier missing from the registry is not passed or failed: a human decides.

## Why judges should trust it

- 60 citations checked in the demo, none rejected; a made-up quote cannot get through.
- 19 of 19 planted traps found across the demo and a swapped scenario (traps moved, clauses
  reworded, layouts changed), and zero false alarms on a clean scenario.
- We publish the weak spot: on clause wordings the generator never uses, the first rules scored
  5/12 on a frozen test set. After improving them on a separate dev set, 12/12. Unknown wordings
  always go to a human.
- A scanned bid is never treated as a Rs 0 bid: it is held out of the ranking.
