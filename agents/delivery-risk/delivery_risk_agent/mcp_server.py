"""
Expose the delivery risk agent as MCP tools, so other agents (Amber, Claude
Desktop, the negotiation agent's orchestrator) can call it.

    pip install mcp
    python -m delivery_risk_agent.mcp_server
"""

try:  # mcp 2.x (current)
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server

from .agent import (tool_delivery_risk, tool_get_reliability, tool_project_impact,
                    tool_simulate_arrival, tool_suggest_actions)

mcp = Server("award-desk-delivery-risk")


@mcp.tool()
def get_reliability(supplier_id: str) -> dict:
    """How often a supplier delivers on time, overall, per season and per item group, learned from
    past orders (outside delays like port or fog are not counted against it). Includes a 90% range."""
    return tool_get_reliability(supplier_id)


@mcp.tool()
def simulate_arrival(bidder_id: str, item_id: str) -> dict:
    """Promised vs simulated arrival dates (P50 / P80) for one item, its need-by date, spare time,
    chance of arriving late and chance of delaying the project."""
    return tool_simulate_arrival(bidder_id, item_id)


@mcp.tool()
def project_impact(bidder_id: str) -> dict:
    """Chance the project slips with this bidder, average slip when it does, and the item and causes
    behind it, from a simulation replayed through the project schedule (CPM)."""
    return tool_project_impact(bidder_id)


@mcp.tool()
def suggest_actions(bidder_id: str) -> dict:
    """Actions that target the real cause of delay (order earlier, air-freight, rail), each valued
    in rupees as slip days saved x delay cost minus the action's cost."""
    return tool_suggest_actions(bidder_id)


@mcp.tool()
def delivery_risk_report() -> dict:
    """Full report for every bidder, sensitivity checks, and the exact fields the negotiation
    agent reads (p_late, days_late_if_late, delay_driver, reliability_score ...)."""
    return tool_delivery_risk()


if __name__ == "__main__":
    mcp.run()
