"""
Expose the spec compliance agent as MCP tools.

    pip install mcp
    python -m spec_compliance_agent.mcp_server
"""

try:  # mcp 2.x (current)
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server

from .agent import (tool_check_submittal, tool_extract_requirements, tool_find_equivalents, tool_price_gaps,
                    tool_spec_compliance_report)

mcp = Server("award-desk-spec-compliance")


@mcp.tool()
def extract_requirements(item_id: str) -> dict:
    """The spec's checkable rules for one BOQ item (parameter, rule, unit, mandatory), each citing the spec page."""
    return tool_extract_requirements(item_id)


@mcp.tool()
def check_submittal(bidder_id: str, item_id: str) -> dict:
    """Requirement-by-requirement result for one bidder and item: complies / deviates / missing /
    not checkable, conflicts between the bid line and the datasheet, citing both documents."""
    return tool_check_submittal(bidder_id, item_id)


@mcp.tool()
def price_gaps(bidder_id: str) -> dict:
    """Critical technical gaps priced in rupees (must fix), minor deviations, and what needs a human."""
    return tool_price_gaps(bidder_id)


@mcp.tool()
def find_equivalents(item_id: str) -> dict:
    """Catalogue products that meet every mandatory requirement for an item, ranked by margin and lead time,
    with a pass / fail per requirement. Never invents a product."""
    return tool_find_equivalents(item_id)


@mcp.tool()
def spec_compliance_report() -> dict:
    """Full report for every bidder plus the technical scope gaps the negotiation agent reads."""
    return tool_spec_compliance_report()


if __name__ == "__main__":
    mcp.run()
