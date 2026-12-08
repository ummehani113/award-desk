"""Find the shared award_common package at the repo root when run from this agent's folder."""
import os
import sys

try:
    import award_common  # noqa: F401
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
