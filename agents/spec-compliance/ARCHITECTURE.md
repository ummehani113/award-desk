# How the spec compliance agent works (for the pitch)

All numbers come from the synthetic data centre tender (`python demo.py`). Makes and models are
fictional. Rs 1 lakh = 100,000.

## The 20-second version

> "Checking supplier documents against the spec is slow, and misses cause rework. We turn the spec
> into rules, read every datasheet and mill certificate, and compare them in code, with units
> converted and grades ordered properly. Every result cites both documents. When something can't be
> checked, like a generator rated in kW with no power factor, we say so and ask, instead of guessing.
> Must-fix gaps are priced and come with compliant alternatives from the catalogue."

## Step 1. The spec becomes rules

Each row of a clause table (Parameter | Requirement | Unit | M/D) is parsed by code:

| Requirement text | Rule |
|---|---|
| not less than 500 N/mm2 | value >= 500 |
| not more than 0.45 | value <= 0.45 |
| 6.25 +/- 10% | 5.625 <= value <= 6.875 |
| Fe500D or better | grade ordering (step 3) |
| Yes | yes / no |
| Dyn11, Copper, XLPE | text equivalence (Cu = copper, HDG = hot-dip galvanised ...) |
| Reputed make | not checkable: a human decides |

Each rule keeps its clause, mandatory/desirable flag and a verified citation on the spec page. If a
page's headings and tables don't line up, that page goes to a human instead of being guessed.

## Step 2. What was offered

**Names.** Datasheets use their own words ("Rated output", "% Z", "FRR"). A name is matched to one
of the same item's spec parameters:

```
score = best text similarity to the spec name or one of its synonyms
      + 0.15 if the units measure the same kind of thing (kVA with MVA, min with h)
accept only if score >= 0.5 and 0.1 ahead of the next parameter; otherwise "unmatched" for a human
```

**Mill test certificates.** For every heat, code computes tensile / 0.2% proof stress. The worst
heat decides each value: A's heat HA102 at 14.5% elongation fails, even though the other two pass.

**Bid line as a second source.** "Modular UPS, 500 kVA" in D's bid vs "400 kVA" on its datasheet is
a conflict, and the worse value is used.

## Step 3. Compare by code

**Units:** families with factors (kVA/MVA, V/kV, min/h, MPa/N/mm2). kW to kVA is not a unit change,
it needs the power factor:

```
kVA = kW / power factor        only if the document states the power factor
```

B writes "1,600 kWe" with none, so its generator is **not checkable**. In the swapped scenario a
datasheet says 1,600 kW with a 0.8 power factor row, which converts to 2,000 kVA and passes.

**Grades:** Fe500D is (500, ductile). It satisfies "Fe500D or better" if strength >= 500 and
ductility is kept: Fe550D passes, Fe550 and Fe500 fail. E350 > E250, M40 > M35, CPCB IV+ > CPCB II.

**Status per requirement:** complies, deviates, missing, not checkable, plus a conflict flag. Every
result cites the spec clause and the datasheet page.

## Step 4. Gaps, severity, equivalents

**Severity (a stated design choice for an engineer to review):** a mandatory requirement on
strength, ductility, capacity, fire, emission, material, voltage or protection is **critical: must
fix**. Impedance, noise, slump, and anything desirable is **minor**: a human accepts or rejects it.

**Price (one gap per item):**

```
cost to close = max(0, compliant market rate - offered rate) x quantity
A, rebar: (Rs 58,000 - Rs 54,520) x 1,800 t = Rs 62.64 lakh
```

**Equivalents:** each catalogue product is checked against every requirement with the same code.
Compliant only if every mandatory requirement is stated AND met; a missing value means
"unconfirmed", never compliant. Ranked by lead time, then margin. For D's UPS: FS-M500 complies;
FS-M400 fails on rating; CP-600X fails on efficiency (95.5% vs 96%).

## Why judges should trust it

- 168 citations checked in the demo, 0 rejected.
- 16 of 16 planted deviations found on the demo and a swapped scenario (other bidders, names and
  units); 0 false alarms on a clean scenario.
- Frozen test of 12 datasheet names the generator never uses, written before the synonym list:
  9/12 with text and units alone, 10/12 after synonyms, **0 wrong matches either way**. Misses go to
  a human.
- It refuses to guess: kW without a power factor, a vague requirement, a missing datasheet, a
  mismatched page all go to a person, with the reason.
