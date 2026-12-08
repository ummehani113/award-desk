"""The optional local AI: off by default, local only, and it can never change a number."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import _paths  # noqa: F401
from award_common import make_llm
from award_common.llm import ollama
from run_award_desk import run_award_desk


def test_off_by_default_and_no_cloud_provider():
    assert make_llm(None) is None and make_llm("none") is None
    with pytest.raises(ValueError):
        make_llm("gemini")                       # cloud AI is not supported: data stays local


def test_ollama_client_talks_to_a_local_server():
    seen = {}

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = json.dumps({"response": "external:RF02"}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        llm = ollama(model="llama3.2", host=f"http://127.0.0.1:{srv.server_port}")
        assert llm("label this") == "external:RF02"
        assert seen["path"] == "/api/generate" and seen["body"]["model"] == "llama3.2"
        assert seen["body"]["options"]["temperature"] == 0
        assert llm.stats()["calls"] == 1 and llm.stats()["failed"] == 0
    finally:
        srv.shutdown()


def _numbers(report):
    n = report["negotiation"]
    return ([(r["bidder_id"], round(r["risk_adjusted_cost_inr"])) for r in n["ranking"]], n["winner"],
            {b: d.get("suggested_ask_text") for b, d in report["deals"].items()})


def test_a_lying_ai_cannot_change_any_number():
    """An AI that returns junk labels and edits amounts in emails: every answer is rejected."""
    def liar(prompt):
        if "Rewrite this procurement email" in prompt:
            return prompt.split("\n\n", 1)[1].replace("lakh", "lakh").replace("1", "9")
        return "probably the port, i think"
    plain = run_award_desk(runs=2000, verbose=False)
    lied = run_award_desk(runs=2000, verbose=False, llm=liar)
    assert _numbers(plain) == _numbers(lied)
    for b, e in lied["emails"].items():
        if e.get("email"):
            assert e["email"] == plain["emails"][b]["email"]          # template kept
            assert "rejected" in e["wording"]


def test_a_good_ai_rewords_emails_but_keeps_numbers():
    def polite(prompt):
        if "Rewrite this procurement email" in prompt:
            return prompt.split("\n\n", 1)[1].replace("Regards,", "Kind regards,")
        return "unknown"
    r = run_award_desk(runs=2000, verbose=False, llm=polite)
    drafted = [e for e in r["emails"].values() if e.get("email")]
    assert drafted and all("Kind regards," in e["email"] for e in drafted)
    assert r["ai"]["emails_reworded"] == len(drafted)


def test_ai_labels_are_listed_in_the_report():
    def labeller(prompt):
        if "Rewrite this procurement email" in prompt:
            raise TimeoutError("slow laptop")
        return "external:RF02" if "RF02" in prompt else "unknown"
    r = run_award_desk(runs=2000, verbose=False, llm=labeller)
    ai = r["ai"]
    # the demo's unexplained remarks ("delayed", "see mail") give no reason, so none go to the AI
    # and its numbers match the rules-only run exactly
    assert ai["remarks_labelled_by_ai"] == []
    plain = run_award_desk(runs=2000, verbose=False)
    assert _numbers(plain) == _numbers(r)
    assert ai["emails_reworded"] == 0                              # timeouts fall back to the template
    assert all("failed" in e["wording"] for e in r["emails"].values() if e.get("email"))
