"""Optional MCP comparison tool: uv run python -m app.mcp.procurement_server"""
from mcp.server.fastmcp import FastMCP
from app.services.quotation_engine import compare_quotations
mcp=FastMCP("procurement-tools")
@mcp.tool()
def compare_vendor_quotes(quotes:list[dict])->dict:
    """Compare normalized structured quotations and flag missing fields."""
    return compare_quotations(quotes)
if __name__=="__main__":mcp.run()
