"""Find the shared award_common package at the repo root when run from this agent's folder."""
import os
import sys

try:
    import award_common  # noqa: F401
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

"""Award Desk - game-theory negotiation agent (hackathon build, synthetic data)."""

from .agent import run_negotiation, run_negotiation_demo  # noqa: E402,F401
