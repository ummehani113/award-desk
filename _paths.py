"""Make the shared package and every agent importable from anywhere in the repo."""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
AGENTS = {name: os.path.join(ROOT, "agents", name)
          for name in ("bid-intelligence", "spec-compliance", "delivery-risk", "negotiation")}
for p in [ROOT, *AGENTS.values()]:
    if p not in sys.path:
        sys.path.insert(0, p)
