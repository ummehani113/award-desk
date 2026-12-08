"""
One MCP server for the whole Award Desk.

    python award_desk_mcp.py

Tools: run_award_desk (all four agents in order) plus the main tool of each agent.
Each agent also has its own server (agents/<name>/..._agent/mcp_server.py).
"""

import os

import _paths  # noqa: F401

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server

from bid_intelligence_agent.agent import tool_bid_intelligence_report
from delivery_risk_agent.agent import tool_delivery_risk
from run_award_desk import run_award_desk as _run
from award_common import make_llm
from spec_compliance_agent.agent import tool_spec_compliance_report

mcp = Server("award-desk")


@mcp.tool()
def run_award_desk(delivery_runs: int = 10000) -> dict:
    """Run all four agents in order (bids -> spec compliance -> delivery risk -> negotiation) on the tender
    pack and return a summary: findings per bidder, the risk-adjusted ranking, conditions of award, deal
    status and email drafts. Full details are written to output/award_desk_report.json."""
    # optional AI: set AWARD_DESK_LLM=ollama (local model) in the MCP server's env
    return _run(runs=delivery_runs, refresh_negotiation_data=False, verbose=False,
                llm=make_llm(os.environ.get("AWARD_DESK_LLM")))


@mcp.tool()
def bid_intelligence_report() -> dict:
    """Agent 1 alone: leveled bids, commercial gaps, terms, collusion screen, pre-qualification."""
    return tool_bid_intelligence_report()


@mcp.tool()
def spec_compliance_report() -> dict:
    """Agent 2 alone: requirement-by-requirement compliance, must-fix gaps, equivalents."""
    return tool_spec_compliance_report()


@mcp.tool()
def delivery_risk_report() -> dict:
    """Agent 3 alone: P(late), days late, delay drivers, reliability, actions."""
    return tool_delivery_risk()


if __name__ == "__main__":
    mcp.run()
