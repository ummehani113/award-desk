"""
Award Desk: the buyer's app.  Run from the repo root:

    python -m streamlit run gui/app.py
"""

import json
import os
import re
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine  # noqa: E402
import explain  # noqa: E402
from award_common import fmt_inr  # noqa: E402

st.set_page_config(page_title="Award Desk", layout="wide", initial_sidebar_state="collapsed")


def inr(x):
    return fmt_inr(x).replace("Rs ", "₹")


st.markdown("""
<style>
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] { visibility: hidden; }
.block-container { padding-top: 2.2rem; max-width: 1240px; }
html, body, [class*="css"] { font-size: 15px; }
h1, h2, h3, h4 { font-weight: 600; letter-spacing: -0.01em; }
.brand { font-size: 1.45rem; font-weight: 700; color: #e8eef5; }
.brand span { color: #4ea1f3; }
.sub { color: #7f90a5; font-size: .85rem; margin-top: -2px; }
.crumbs { color: #5f7086; font-size: .85rem; margin: .2rem 0 1rem 0; letter-spacing: .02em; }
.crumbs b { color: #e8eef5; font-weight: 600; }
.tile { background: #131e2b; border: 1px solid #1c2a3a; border-radius: 10px; padding: 14px 16px; height: 100%; }
.tile .v { font-size: 1.55rem; font-weight: 650; color: #e8eef5; line-height: 1.2; }
.tile .l { color: #7f90a5; font-size: .78rem; margin-top: 4px; }
.tile .v.blue { color: #4ea1f3; } .tile .v.red { color: #f07171; } .tile .v.amber { color: #e5b454; }
.panel { background: #131e2b; border: 1px solid #1c2a3a; border-radius: 10px; padding: 4px 0; }
.panel-h { color: #7f90a5; font-size: .72rem; letter-spacing: .08em; text-transform: uppercase; padding: 12px 16px 8px; }
.row { display: flex; align-items: center; justify-content: space-between; padding: 12px 16px; border-top: 1px solid #1a2736; }
.row .t { color: #e8eef5; font-weight: 600; }
.row .s { color: #6f8197; font-size: .8rem; margin-top: 2px; }
.row .n { font-weight: 650; color: #e8eef5; font-variant-numeric: tabular-nums; }
.row.sel { background: #172636; }
.tag { display: inline-block; font-size: .66rem; font-weight: 700; letter-spacing: .06em; padding: 2px 7px;
       border-radius: 4px; margin-left: 8px; vertical-align: 2px; }
.t-hold { color: #f07171; background: rgba(240,113,113,.12); }
.t-fix  { color: #e5b454; background: rgba(229,180,84,.12); }
.t-ok   { color: #5fcf86; background: rgba(95,207,134,.12); }
.t-rec  { color: #4ea1f3; background: rgba(78,161,243,.14); }
.kv { display: flex; justify-content: space-between; gap: 12px; padding: 7px 0; border-bottom: 1px solid #1a2736; font-size: .9rem; }
.kv span:first-child { color: #7f90a5; } .kv span:last-child { color: #e8eef5; font-variant-numeric: tabular-nums; text-align: right; }
.note { background: #18263a; border-radius: 8px; padding: 10px 12px; color: #c4d0de; font-size: .88rem; margin-top: 10px; }
.bar { display: flex; height: 8px; border-radius: 4px; overflow: hidden; background: #1a2736; margin: 10px 0 4px; gap: 2px; }
.bar div { height: 100%; }
.legend { color: #7f90a5; font-size: .75rem; }
.legend i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin: 0 4px 0 10px; }
.act-n { color: #5f7086; font-weight: 600; font-size: .85rem; }
.act-t { color: #e8eef5; font-weight: 600; }
.act-s { color: #7f90a5; font-size: .83rem; margin: 2px 0 0 1.9rem; }
div[data-testid="stPopover"] { margin-top: -4px; }
.foot { color: #4d5d70; font-size: .75rem; margin-top: 2.5rem; text-align: center; }
div[data-testid="stVerticalBlockBorderWrapper"] { border-color: #1c2a3a !important; background: #131e2b; }
.stButton > button, .stDownloadButton > button { border-radius: 8px; }
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
S = st.session_state
for k, v in {"stage": "upload", "run": None, "actions": {}, "corrections": {}, "delay_cost": 1_500_000,
             "bids": {}, "extras": {}, "chat": [], "saved": None, "runs": 10_000, "pick": None}.items():
    S.setdefault(k, v)
engine.ensure_company_data()
tender = json.load(open(engine.company_path("negotiation/agent_inputs_stub.json"), encoding="utf-8"))["tender"]


@st.cache_data(show_spinner=False, ttl=30)
def ollama_models():
    return explain.ollama_models()


def tile(col, value, label, tone=""):
    col.markdown(f'<div class="tile"><div class="v {tone}">{value}</div><div class="l">{label}</div></div>',
                 unsafe_allow_html=True)


def tag(text, kind):
    return f'<span class="tag t-{kind}">{text}</span>'


# ---------------------------------------------------------------------------
# Human actions: one list, built from what the agents could not decide
# ---------------------------------------------------------------------------
def split_evidence(note):
    note = re.sub(r"^Signs of coordination with [A-Z0-9, ]+:\s*", "",
                  note.replace("This is a flag, not an accusation.", ""))
    ev, depth, cur = [], 0, ""
    for ch in note:
        depth += (ch == "(") - (ch == ")")
        if ch == ";" and depth == 0:
            ev.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return [e[0].upper() + e[1:] for e in ev + [cur.strip()] if e]


def build_actions(run):
    r1, r2 = run["r1"], run["r2"]
    items, groups = [], {}
    for b, v in r1["bidders"].items():
        if v.get("collusion_group"):
            groups.setdefault(v["collusion_group"], []).append(b)
    for g, members in groups.items():
        members = sorted(members)
        names = " and ".join(members)
        items.append({"id": f"col|{g}", "kind": "Collusion", "bidders": members,
                      "title": f"{names} may be coordinating their bids",
                      "sub": "Bids on hold get no deal or email until cleared",
                      "detail": split_evidence(explain.humanize(r1["bidders"][members[0]]["collusion_note"])),
                      "source": "Bid intelligence agent · bids, supplier registry, past tenders",
                      "options": ["Keep on hold", f"Clear {names}"]})
    for b, v in sorted(r2["bidders"].items()):
        for g in v["technical_scope_gaps"]:
            what = g["description"].split(" does not meet spec: ")
            items.append({"id": f"fix|{b}|{g['item_id']}", "kind": "Spec", "bidders": [b],
                          "title": f"{b} · {what[0]} does not meet spec",
                          "sub": f"{what[-1]} · cost to close {inr(g['cost_to_close_inr'])}",
                          "detail": [g["source"]] + [f"Compliant alternative: {e['make']} {e['model']}"
                                                     for e in g.get("equivalents", {}).get("compliant", [])[:2]],
                          "source": "Spec compliance agent", "options": ["Require fix", "Waive"]})
    for x in run["inputs"]["bidders"]:
        for q in x.get("clarifications", []):
            short = re.sub(r"^Please (confirm|address|clarify|state|send)( which applies| this clause)?:?,?\s*", "", q)
            short = short[:1].upper() + short[1:]
            items.append({"id": f"q|{x['bidder_id']}|{q}", "kind": "Question", "bidders": [x["bidder_id"]],
                          "title": f"{x['bidder_id']} · {short if len(short) < 90 else short[:87] + '…'}",
                          "sub": "Not clear from the documents", "detail": [q],
                          "source": "Bid intelligence and spec compliance agents",
                          "options": ["Ask in email", "Don't ask"]})
    return items


def decisions():
    d = engine.default_decisions()
    d["corrections"] = dict(S.corrections)
    for it in S.get("action_items", []):
        ch = S.get(f"a_{it['id']}")
        if not ch:
            continue
        if it["kind"] == "Collusion" and ch.startswith("Clear"):
            d["cleared"] += it["bidders"]
        elif it["kind"] == "Spec" and ch == "Waive":
            _, b, item = it["id"].split("|", 2)
            d["waived"].append([b, item])
        elif it["kind"] == "Question" and ch == "Don't ask":
            _, b, q = it["id"].split("|", 2)
            d["dropped_questions"].append([b, q])
    return d


def r4_now(cost=None):
    return engine.negotiate(S.run, decisions(), cost if cost is not None else S.delay_cost)


def ensure_thresholds(d):
    key = json.dumps(d, sort_keys=True)
    if S.get("thr_key") != key:
        S.thr, S.thr_key = engine.thresholds(S.run, d), key
    return S.thr


# ---------------------------------------------------------------------------
# Header + nav
# ---------------------------------------------------------------------------
h1, h2 = st.columns([2.2, 1.6], vertical_alignment="center")
h1.markdown(f'<div class="brand">Award<span>Desk</span></div><div class="sub">{tender["package"]} · '
            f'{tender["tender_id"]}</div>', unsafe_allow_html=True)
with h2:
    page = st.segmented_control("nav", ["Award", "Ask", "Company data"], default="Award",
                                label_visibility="collapsed", key="nav", width="stretch")
page = page or "Award"
st.markdown('<div style="height:1px;background:#1c2a3a;margin:.6rem 0 1rem"></div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Award: Upload › Review › Award
# ---------------------------------------------------------------------------
def crumbs():
    names = [("upload", "Upload"), ("review", "Review"), ("award", "Award")]
    st.markdown('<div class="crumbs">' + "&nbsp;&nbsp;›&nbsp;&nbsp;".join(
        f"<b>{n}</b>" if k == S.stage else n for k, n in names) + "</div>", unsafe_allow_html=True)


def page_upload():
    left, right = st.columns([1.7, 1], gap="large")
    with left:
        st.markdown("#### Bids")
        files = st.file_uploader("Bid PDFs, one per bidder", type=["pdf"], accept_multiple_files=True)
        if files:
            S.bids = {}
            for i, f in enumerate(files):
                m = re.match(r"(?i)bid[_\- ]?([A-Za-z0-9]+)\.pdf$", f.name)
                S.bids[(m.group(1) if m else chr(65 + i)).upper()] = f.getvalue()
        if st.button("Load sample bids", type="tertiary"):
            S.bids = engine.demo_bids()
        if S.bids:
            st.markdown(" ".join(tag(f"BID {b}", "rec") for b in sorted(S.bids)), unsafe_allow_html=True)
        st.markdown("&nbsp;")
        with st.expander("More documents"):
            e = S.extras
            f = st.file_uploader("Bill of quantities (CSV)", type=["csv"], key="u_boq")
            if f: e["boq"] = f.getvalue()
            f = st.file_uploader("Specification (PDF)", type=["pdf"], key="u_spec")
            if f: e["spec_pdf"] = f.getvalue()
            fs = st.file_uploader("Datasheets and mill certificates (PDF)", type=["pdf"], accept_multiple_files=True,
                                  key="u_subs")
            if fs: e["submittals"] = {x.name: x.getvalue() for x in fs}
            f = st.file_uploader("Delivery history (CSV)", type=["csv"], key="u_hist")
            if f: e["delivery_history"] = f.getvalue()
            st.caption("Anything not uploaded is taken from Company data.")
    with right:
        st.markdown("#### Settings")
        S.delay_cost = int(st.number_input("Cost of one day of delay (₹ lakh)", 0.0, 100.0, S.delay_cost / 1e5,
                                           0.5) * 1e5)
        S.wi = S.delay_cost / 1e5
        S.runs = st.select_slider("Delivery simulation runs", [2_000, 5_000, 10_000, 20_000], S.runs)
        st.markdown("&nbsp;")
        if st.button("Run", type="primary", disabled=len(S.bids) < 2, width="stretch"):
            run_agents()


def run_agents():
    S.actions, S.corrections, S.saved, S.pick = {}, {}, None, None
    for k in [k for k in S if str(k).startswith(("a_", "ok_", "em_", "pick_seg"))]:
        del S[k]
    S.run_dir = engine.new_run(S.bids, **S.extras)
    bar = st.progress(0, "Reading bids and screening for collusion…")
    msgs = {1: "Checking datasheets against the spec…", 2: "Simulating delivery…", 3: "Ranking and drafting…"}
    S.run = engine.run_agents(S.run_dir, runs=S.runs,
                              on_step=lambda i, n, r: bar.progress(i * 25, msgs.get(i, "")))
    bar.progress(100, "Done")
    S.action_items = build_actions(S.run)
    S.stage = "review"
    st.rerun()


def page_review():
    items = S.action_items
    resolved = sum(1 for it in items if S.get(f"a_{it['id']}"))
    r1 = S.run["r1"]
    cheap = min(r1["bidders"].items(), key=lambda kv: kv[1]["quoted_total_inr"])
    c = st.columns(4)
    tile(c[0], len(r1["bidders"]), "Bids received")
    tile(c[1], inr(cheap[1]["quoted_total_inr"]), f"Lowest quote · Bidder {cheap[0]}")
    tile(c[2], len(items), "Decisions needed")
    tile(c[3], f"{resolved} / {len(items)}", "Resolved", "blue" if resolved == len(items) else "amber")
    st.markdown("&nbsp;")
    st.markdown("#### Action required")
    for i, it in enumerate(items, 1):
        with st.container(border=True):
            a, b = st.columns([3.2, 1.5], vertical_alignment="center")
            with a:
                kind = {"Collusion": tag("HOLD", "hold"), "Spec": tag("FIX", "fix"), "Question": tag("ASK", "rec")}[it["kind"]]
                st.markdown(f'<span class="act-n">{i:02d}</span>&nbsp;&nbsp;&nbsp;<span class="act-t">{it["title"]}</span>'
                            f'{kind}<div class="act-s">{it["sub"]}</div>', unsafe_allow_html=True)
            with b:
                st.segmented_control("Decision", it["options"], key=f"a_{it['id']}",
                                     label_visibility="collapsed", width="stretch")
                with st.popover("Details", type="tertiary"):
                    for dd in it["detail"]:
                        st.markdown(f"- {dd}")
                    st.caption(it["source"])
    with st.expander("Bid lines as read"):
        rows = pd.DataFrame(engine.extracted_lines(S.run))
        for k, v in S.corrections.items():
            bb, item = k.split("|")
            rows.loc[(rows.Bidder == bb) & (rows.Item == item), "Rate (₹)"] = v
        ids = sorted(rows.Bidder.unique())
        bidder = st.segmented_control("Bidder", ids, default=ids[0], key="lines_b") or ids[0]
        view = rows[rows.Bidder == bidder][["Item", "As quoted", "Unit", "Qty", "Rate (₹)", "Source"]]
        ed = st.data_editor(view, hide_index=True, width="stretch", key=f"ed_{bidder}",
                            disabled=["Item", "As quoted", "Unit", "Qty", "Source"])
        orig = {l["item_id"]: l["unit_rate_inr"] for l in S.run["bid_lines"][bidder]}
        for _, r in ed.iterrows():
            k = f"{bidder}|{r['Item']}"
            if abs(float(r["Rate (₹)"]) - orig[r["Item"]]) > 1e-6:
                S.corrections[k] = float(r["Rate (₹)"])
            else:
                S.corrections.pop(k, None)
        st.caption("Correct a misread rate here. The ranking uses your figure.")
    st.markdown("&nbsp;")
    a, mid, b = st.columns([1, 3, 1.3], vertical_alignment="center")
    if a.button("Back", width="stretch"):
        S.stage = "upload"
        st.rerun()
    if resolved < len(items):
        mid.markdown(f'<div style="text-align:right;color:#7f90a5;font-size:.85rem">{len(items) - resolved} '
                     f'decision(s) left</div>', unsafe_allow_html=True)
    if b.button("Continue to award", type="primary", width="stretch", disabled=resolved < len(items)):
        S.stage = "award"
        st.rerun()


def page_award():
    S.setdefault("wi", S.delay_cost / 1e5)
    r4 = r4_now(int(S.wi * 1e5))
    win = r4["winner"]
    rows = r4["ranking"]
    wrow = next(r for r in rows if r["bidder_id"] == win)
    cheap = min(rows, key=lambda r: r["quoted_total_inr"])
    cp = r4.get("closest_pair") or {}
    c = st.columns(4)
    tile(c[0], f"Bidder {win}", "Recommended", "blue")
    tile(c[1], inr(wrow["risk_adjusted_cost_inr"]), "True cost: price + gaps + delay risk")
    tile(c[2], inr(cheap["quoted_total_inr"]), f"Lowest quote · Bidder {cheap['bidder_id']}")
    tile(c[3], "Tie" if cp.get("statistical_tie") else inr(cp.get("gap_inr", 0)),
         f"{' vs '.join(cp.get('bidders', []))} · simulation error ±{inr(cp.get('noise_band_inr', 0))}",
         "amber" if cp.get("statistical_tie") else "")
    st.markdown("&nbsp;")
    left, right = st.columns([1.25, 1], gap="medium")
    r2 = S.run["r2"]["bidders"]
    d = decisions()
    ids = [r["bidder_id"] for r in rows]
    if S.get("pick_seg") not in ids:
        S.pick_seg = win
    S.pick = S.pick_seg
    with left:
        html = '<div class="panel"><div class="panel-h">Ranked by true cost</div>'
        for r in rows:
            b = r["bidder_id"]
            tags = ""
            if b == win:
                tags += tag("RECOMMENDED", "rec")
            if r.get("collusion_flag"):
                tags += tag("ON HOLD", "hold")
            mf = [g for g in r2.get(b, {}).get("technical_scope_gaps", []) if [b, g["item_id"]] not in d["waived"]]
            if mf:
                tags += tag("FIX REQUIRED", "fix")
            p = r["parts"]
            html += (f'<div class="row {"sel" if b == (S.pick or win) else ""}"><div>'
                     f'<div class="t">{r["rank"]}&nbsp;&nbsp;Bidder {b}{tags}</div>'
                     f'<div class="s">Quote {inr(p["quoted_price"]["value"])} · gaps {inr(p["scope_gaps"]["value"])} · '
                     f'delay {inr(p["expected_delay_cost"]["value"])}</div></div>'
                     f'<div class="n">{inr(r["risk_adjusted_cost_inr"])}</div></div>')
        st.markdown(html + "</div>", unsafe_allow_html=True)
        st.markdown("&nbsp;")
        st.slider("Cost of one day of delay (₹ lakh)", 0.0, 50.0, step=0.1, key="wi")
        flips = [t for t in ensure_thresholds(d) if t["before"][0] != t["after"][0] or t["before"][3] != t["after"][3]]
        if flips:
            st.caption("  ·  ".join(explain.describe_threshold(t).replace("Rs ", "₹") for t in flips))
    with right:
        S.pick = st.segmented_control("Bidder", ids, key="pick_seg", label_visibility="collapsed",
                                      width="stretch") or win
        detail(r4, S.pick)
    st.markdown("&nbsp;")
    emails(r4)


def detail(r4, b):
    row = next(r for r in r4["ranking"] if r["bidder_id"] == b)
    p, x3 = row["parts"], S.run["r3"]["bidders"].get(b, {})
    q, g, dl = p["quoted_price"]["value"], p["scope_gaps"]["value"], p["expected_delay_cost"]["value"]
    base = min(r["quoted_total_inr"] for r in r4["ranking"])
    top = max(r["risk_adjusted_cost_inr"] for r in r4["ranking"]) - base
    w = lambda v: f"{max(v, 0) / top * 100:.1f}%" if top else "0%"
    deal = r4["deals"].get(b, {})
    if b == r4["winner"]:
        why = "Lowest true cost among bids not on hold."
        if deal.get("suggested_ask_text"):
            why += " " + deal["suggested_ask_text"].replace("Rs ", "₹") + "."
    elif row.get("collusion_flag"):
        why = "On hold for the collusion review. " + (deal.get("ahead_text") or "")
    else:
        why = (deal.get("gap_to_win_text") or "").replace("Rs ", "₹") + "."
        rd = deal.get("recommended_deal")
        if rd:
            steps = [s["ask"].replace("Fix at no extra charge: ", "").replace(" not included (ex-works)", " included")
                     for s in rd["steps"] if not s.get("must_fix")]
            why += " Can win if it agrees to: " + "; ".join(x[:1].lower() + x[1:] for x in steps) + "."
    kvs = [("Quoted", inr(q)), ("Scope gaps and fixes", inr(g)), ("Expected delay cost", inr(dl)),
           ("Chance of delaying the project", f"{x3.get('p_late', {}).get('value', 0):.0%}"),
           ("Supplier on-time record", f"{row.get('reliability_score', 0):.0%}")]
    conds = (r4.get("conditions_of_award") or {}).get(b, [])
    if conds:
        kvs.append(("Condition of award", conds[0].split(" does not")[0]))
    st.markdown(
        f'<div class="tile"><div class="v" style="font-size:1.2rem">Bidder {b}</div>'
        f'<div class="l">{inr(row["risk_adjusted_cost_inr"])} true cost · rank {row["rank"]}</div>'
        f'<div class="bar"><div style="width:{w(q - base)};background:#4ea1f3"></div>'
        f'<div style="width:{w(g)};background:#e5b454"></div><div style="width:{w(dl)};background:#3fb6a8"></div></div>'
        f'<div class="legend">Cost above the lowest quote: <i style="background:#4ea1f3"></i>price'
        f'<i style="background:#e5b454"></i>gaps<i style="background:#3fb6a8"></i>delay risk</div><br>'
        + "".join(f'<div class="kv"><span>{k}</span><span>{v}</span></div>' for k, v in kvs)
        + f'<div class="note">{why}</div></div>', unsafe_allow_html=True)


def emails(r4):
    st.markdown("#### Emails")
    drafted = [(b, e) for b, e in sorted(r4["emails"].items(), key=lambda kv: (kv[0] != r4["winner"], kv[0]))
               if e.get("email")]
    held = [b for b, e in r4["emails"].items() if not e.get("email")]
    if drafted:
        tabs = st.tabs([f"Bidder {b}" for b, _ in drafted])
        for t, (b, e) in zip(tabs, drafted):
            with t:
                st.text_area("Draft", e["email"].split("\n--\n")[0].replace("Rs ", "₹"), height=330, key=f"em_{b}_{hash(e['email'])}",
                             label_visibility="collapsed")
                st.checkbox(f"Approve email to {b}", key=f"ok_{b}")
    if held:
        st.caption(f"No email to {', '.join(sorted(held))} while on hold.")
    st.markdown("&nbsp;")
    a, b2, c = st.columns([1, 1, 1.4], vertical_alignment="bottom")
    ids = [r["bidder_id"] for r in r4["ranking"]]
    awarded = a.selectbox("Award to", ids, index=ids.index(r4["winner"]))
    quote = next(r["quoted_total_inr"] for r in r4["ranking"] if r["bidder_id"] == awarded)
    ask = r4["deals"].get(awarded, {}).get("suggested_ask_inr") or 0
    price = b2.number_input("Agreed price (₹ crore)", 0.0, 10_000.0, round((quote - ask) / 1e7, 2), 0.01,
                            key=f"price_{awarded}",
                            help="Defaults to the quote minus the best-and-final ask. Enter the price actually agreed.")
    if c.button(f"Award to {awarded} and save", type="primary", width="stretch"):
        engine.save_to_history(S.run, r4, awarded, {awarded: price})
        S.saved = (awarded, price)
    if S.saved:
        sent = [b for b, _ in drafted if S.get(f"ok_{b}")]
        st.success(f"Awarded to {S.saved[0]} at ₹{S.saved[1]:.2f} crore and saved to Past tenders."
                   + (f" Approved emails: {', '.join(sent)}." if sent else ""))
    st.markdown("&nbsp;")
    a, _ = st.columns([1, 4])
    if a.button("Back to review", width="stretch"):
        S.stage = "review"
        st.rerun()


# ---------------------------------------------------------------------------
# Ask
# ---------------------------------------------------------------------------
def page_ask():
    if S.run is None:
        st.markdown('<div class="note">Run an award first. Then ask why a bidder won, why a bid is on hold, or what '
                    'happens if delay costs change.</div>', unsafe_allow_html=True)
        return
    models = ollama_models()
    left, right = st.columns([2.6, 1], gap="large")
    with right:
        opts = ["Built-in"] + [f"Local AI · {m}" for m in (models or [])]
        mode = st.selectbox("Answer with", opts, index=1 if models else 0)
        st.caption("Answers use only this award's figures. AI answers are checked number by number.")
        r4s = r4_now()
        win = r4s["winner"]
        cheap = min(r4s["ranking"], key=lambda r: r["quoted_total_inr"])["bidder_id"]
        held = [r["bidder_id"] for r in r4s["ranking"] if r.get("collusion_flag")]
        fixes = [b for b, v in sorted(S.run["r2"]["bidders"].items()) if v["technical_scope_gaps"]]
        qs = [f"Why did {win} win?"] + ([f"Why is {held[0]} on hold?"] if held else [])
        if cheap != win:
            qs.append(f"Why not the lowest quote ({cheap})?")
        if fixes:
            qs.append(f"What must {next((b for b in fixes if b != win), fixes[0])} fix?")
        qs.append("What if delay costs change?")
        sugg = st.radio("Suggested", qs, key="sugg", index=None)
        if st.button("Clear", type="tertiary"):
            S.chat = []
            st.rerun()
    with left:
        box = st.container(height=500, border=False)
        for m in S.chat:
            with box.chat_message(m["role"]):
                st.markdown(m["content"])
                if m.get("sources"):
                    st.caption("Sources: " + " · ".join(m["sources"][:4]))
        q = st.chat_input("Ask about this award")
        if not q and sugg and S.get("last_sugg") != sugg:
            q = sugg
        S.last_sugg = sugg
        if q:
            r4 = r4_now()
            d = decisions()
            F = explain.facts(S.run, r4, d, ensure_thresholds(d))
            if mode.startswith("Local AI"):
                with st.spinner("Thinking…"):
                    ans, used, note = explain.ollama_answer(q, F, S.chat, mode.split("· ", 1)[1])
            else:
                ans, used = explain.builtin_answer(q, F)
            S.chat.append({"role": "user", "content": q})
            S.chat.append({"role": "assistant", "content": ans.replace("Rs ", "₹"),
                           "sources": sorted({f["source"].split(":")[0].split(";")[0] for f in used})})
            st.rerun()


# ---------------------------------------------------------------------------
# Company data
# ---------------------------------------------------------------------------
def page_data():
    left, right = st.columns([1, 3.2], gap="large")
    names = [t[0] for t in engine.COMPANY_TABLES]
    with left:
        pick = st.radio("Records", names, label_visibility="collapsed")
        st.markdown("&nbsp;")
        if st.button("Restore original data", type="tertiary"):
            engine.ensure_company_data(reset=True)
            st.rerun()
    label, rel, used = next(t for t in engine.COMPANY_TABLES if t[0] == pick)
    with right:
        df = pd.read_csv(engine.company_path(rel))
        st.markdown(f"#### {label}")
        st.caption(f"{len(df)} records · read by {used}")
        flt = st.text_input("Search", placeholder="Search", key="flt_" + rel, label_visibility="collapsed")
        view = df[df.astype(str).apply(lambda r: r.str.contains(flt, case=False, regex=False)).any(axis=1)] if flt else df
        st.dataframe(view, width="stretch", hide_index=True, height=420)
        a, b, _ = st.columns([1, 1.4, 1.6])
        a.download_button("Download CSV", df.to_csv(index=False).encode(), os.path.basename(rel), width="stretch")
        with b.popover("Replace with CSV", width="stretch"):
            up = st.file_uploader("Same columns as the current table", type=["csv"], key="up_" + rel)
            if up is not None and S.get("last_up") != (rel, up.name, up.size):
                try:
                    engine.replace_company_file(rel, up.getvalue())
                    S.last_up = (rel, up.name, up.size)
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))


if page == "Award":
    if S.stage != "upload" and S.run is None:
        S.stage = "upload"
    crumbs()
    {"upload": page_upload, "review": page_review, "award": page_award}[S.stage]()
elif page == "Ask":
    page_ask()
else:
    page_data()

st.markdown('<div class="foot">Demo data · fictional suppliers</div>', unsafe_allow_html=True)
