"""
Expose the bid intelligence agent as MCP tools.

    pip install mcp
    python -m bid_intelligence_agent.mcp_server
"""

try:  # mcp 2.x (current)
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server

from .agent import (tool_bid_intelligence_report, tool_collusion_screen, tool_extract_bid, tool_level_bids,
                    tool_prequalify, tool_should_cost)

mcp = Server("award-desk-bid-intelligence")


@mcp.tool()
def extract_bid(bidder_id: str) -> dict:
    """Line items read from one bid PDF, matched to the BOQ, with page citations, unit conversions,
    arithmetic checks, missing BOQ items and the stated vs computed total."""
    return tool_extract_bid(bidder_id)


@mcp.tool()
def level_bids() -> dict:
    """Every bid on the same basis as a low / expected / high range: missing items priced from other
    bids, GST and freight terms, price-variation clauses. Each adjustment cites the bid page."""
    return tool_level_bids()


@mcp.tool()
def should_cost(item_id: str) -> dict:
    """Market benchmark for one BOQ item and how each bid's rate compares (vs market, vs other bids)."""
    return tool_should_cost(item_id)


@mcp.tool()
def collusion_screen() -> dict:
    """Pairs of bidders with signs of coordination (identical odd rates, constant price ratio with a
    chance test, shared directors / address, past rotation), each with evidence. A flag, not an accusation."""
    return tool_collusion_screen()


@mcp.tool()
def prequalify(bidder_id: str) -> dict:
    """Licence validity and turnover checks from the supplier registry, with the registry row cited."""
    return tool_prequalify(bidder_id)


@mcp.tool()
def bid_intelligence_report() -> dict:
    """Full report for every bidder plus the fields the negotiation agent reads."""
    return tool_bid_intelligence_report()


if __name__ == "__main__":
    mcp.run()
