"""
Optional AI model for Award Desk. Off by default: every agent works without it.

    llm = make_llm("ollama")    # local model on this machine; OLLAMA_MODEL (default llama3.2)
    llm("prompt") -> str

Local only, on purpose: bids, prices and supplier names are confidential, so nothing is sent
to a cloud AI service. The model runs on the buyer's own machine through Ollama.

The model is only ever asked to pick a label from a fixed list, pick one of the top 3 BOQ
matches, or reword an email. The agents check every answer (allowed label? same numbers?) and
fall back to their rules if the answer is wrong or the call fails. It never produces a number.
Uses only the standard library, so no extra install is needed.
"""

import json
import os
import urllib.request

class LLM:
    """A callable str -> str that also counts calls, so the report can say how the AI was used."""

    def __init__(self, provider, model, call):
        self.provider, self.model, self._call = provider, model, call
        self.calls = self.failed = 0

    def __call__(self, prompt):
        self.calls += 1
        try:
            return self._call(prompt)
        except Exception:
            self.failed += 1
            raise                      # the agent catches it and keeps its rule-based answer

    def stats(self):
        return {"provider": self.provider, "model": self.model, "calls": self.calls, "failed": self.failed}


def _post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def ollama(model=None, host=None, timeout=180):   # laptops without a GPU can be slow
    model = model or os.environ.get("OLLAMA_MODEL", "llama3.2")
    host = host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")

    def call(prompt):
        data = _post(f"{host}/api/generate",
                     {"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0}},
                     {}, timeout)
        return data["response"]
    return LLM("ollama", model, call)


def make_llm(provider=None, model=None):
    """provider: None/'none' -> no AI, 'ollama' -> local model. No cloud provider, by design."""
    if not provider or provider == "none":
        return None
    if provider == "ollama":
        return ollama(model)
    raise ValueError(f"Unknown --llm {provider!r}: use ollama or none (cloud AI is not supported: tender data stays on this machine)")
