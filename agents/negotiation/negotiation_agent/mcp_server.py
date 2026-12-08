"""
Expose the negotiation agent as MCP tools, so other agents (e.g. Claude
Desktop) can call it.

    pip install mcp
    python -m negotiation_agent.mcp_server

The team's main MCP server can import these same functions instead of
running this file separately.
"""

try:  # mcp 2.x (current)
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server

from .agent import tool_estimate_room, tool_break_even_deals, tool_draft_email

mcp = Server("award-desk-negotiation")


@mcp.tool()
def estimate_negotiation_room(bidder_id: str) -> dict:
    """Estimate how much a bidder can still drop its price (3 methods: cost floor,
    sealed-bid auction theory, past negotiation history). Returns estimates with confidence."""
    return tool_estimate_room(bidder_id)


@mcp.tool()
def break_even_deals(delay_cost_per_day_inr: float | None = None) -> dict:
    """Rank bidders by risk-adjusted cost and return the smallest deal that would make
    each non-winning bidder win (price cut, fix scope gaps, faster delivery)."""
    return tool_break_even_deals(delay_cost_per_day_inr=delay_cost_per_day_inr)


@mcp.tool()
def draft_negotiation_email(bidder_id: str) -> dict:
    """Draft (never send) the clarification / best-and-final email for one bidder.
    Emails are held for bidders with a collusion flag."""
    return tool_draft_email(bidder_id)


if __name__ == "__main__":
    mcp.run()
