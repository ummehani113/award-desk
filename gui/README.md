# Award Desk app (GUI)

The buyer's screen for Award Desk: upload the quotations, watch the four agents work, make the
human decisions, see the winner, test the delay cost, approve the emails, and save the tender to
the company's history. It calls the real agents; no agent code is changed.

## Run it

```bash
python -m pip install -r requirements.txt   # from the repo root (adds streamlit and pandas)
python -m streamlit run gui/app.py   # opens http://localhost:8501
python -m pytest gui/test_gui.py     # 11 GUI tests
```

Optional local AI for the chat: install Ollama, run `ollama pull llama3.2`, keep Ollama running,
then restart the app. The chat's "Answer with" box will list the model. Nothing leaves the machine.

## Screens

Top navigation: **Award**, **Ask**, **Company data**.

**Award** runs in three stages: Upload › Review › Award.
- *Upload*: bid PDFs (or "Load sample bids"), optional tender documents under "More documents",
  the delay cost per day, then **Run**. A progress bar follows the four agents.
- *Review*: one numbered **Action required** list, one row per decision the agents leave to a person:
  possible collusion (Keep on hold / Clear), spec failures (Require fix / Waive), and unclear points
  (Ask in email / Don't ask). "Details" shows the evidence and source. "Bid lines as read" lets you
  correct a misread rate. Award unlocks when every row is decided.
- *Award*: recommended supplier, true cost, lowest quote and tie check as tiles; the ranking list with
  status tags; a detail panel per bidder; the delay-cost slider with computed tipping points; the email
  drafts to approve; and **Award and save**, which adds the tender to Past tenders.

**Ask**: questions such as "Why did C win?". Built-in answers come straight from the award's figures.
With Ollama running, a local model writes the answer from the same facts; code checks every number in
it and falls back to the built-in answer if one isn't in the figures.

**Company data**: past tenders, supplier registry, market prices, delivery history, routes, risk
factors, schedule, BOQ, product catalogue. Search, download, or replace with a CSV that has the same
columns. Stored in `gui/company_data/` (created from `agents/*/data` on first run). "Restore original
data" resets it, which is handy between video takes. Run files go to the system temp folder.

## Limits (say these honestly)

- The agents were built and tested on the synthetic tender's PDF layouts. A scanned PDF or a very
  different quotation layout may not be read correctly; anything unreadable goes to human review.
- Delivery risk needs each bidder's delivery schedule (`bid_lead_times.csv`); the upload step warns
  when a bidder has none.
- Approving an email does not send it.

## Demo numbers (sample quotations, ₹15 lakh/day)

C wins; A ranks first but is held for the collusion review; A and C are a statistical tie.
Tipping points (computed): B wins below about ₹50,000/day; A and C are a tie between about
₹14.9 and ₹16.45 lakh/day; C overtakes A at the top at about ₹15.64 lakh/day and beats it by more
than the simulation error above about ₹16.45 lakh/day.
