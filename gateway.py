"""Local MCP composition of unchanged upstream implementations. QA only: no credentials or provider network."""
import asyncio
from contextlib import AsyncExitStack
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

ADS = frozenset({
    "google_ads_demographic_breakdown", "google_ads_geo_performance",
    "google_ads_hourly_breakdown", "google_ads_device_breakdown",
    "google_ads_shopping_performance", "google_ads_display_performance",
    "google_ads_video_performance", "google_ads_landing_page_performance",
    "google_ads_audience_performance", "google_ads_budget_pacing",
    "google_ads_auction_insights", "google_ads_change_history",
    "google_ads_quality_score", "google_ads_call_metrics",
    "google_ads_extension_performance", "google_ads_asset_report",
    "google_ads_get_asset_group_performance", "google_ads_daily_trend",
})
SHOP = frozenset({
    "merchant_data_sources", "merchant_product_issues", "merchant_report_query",
    "merchant_products", "merchant_account_issues", "pagespeed",
    "indexing_status", "ga4_compare", "ga4_key_event_audit",
    "gsc_moves", "gsc_opportunities", "gsc_inspect_url",
})
server = Server("webactueel-marketing-engine")

async def all_tools(session):
    tools = []
    cursor = None
    for _ in range(100):
        page = await session.list_tools(cursor=cursor)
        tools.extend(page.tools)
        cursor = page.nextCursor
        if cursor is None:
            return tools
    raise RuntimeError("UPSTREAM_TOOL_PAGINATION_LIMIT")

async def run():
    # No inherited secrets, shared client config, credential volumes or live routes.
    with tempfile.TemporaryDirectory(prefix="wa-marketing-") as root:
        root = Path(root)
        async with AsyncExitStack() as stack:
            sources = [
                ("agent", "/usr/local/bin/node", ["/opt/agent/packages/mcp/dist/cli.js", "serve"], "", None),
                ("ads", sys.executable, ["-B", "/opt/ads/server.py", "serve", "--transport", "stdio", "--surface", "full"], "/opt/ads-deps", ADS),
                ("shop", sys.executable, ["-B", "-m", "google_ecommerce_mcp"], "/opt/ecommerce-deps", SHOP),
            ]
            routes = {}
            catalog = []
            counts = {}
            for name, command, args, pythonpath, selected in sources:
                home = root / name
                home.mkdir(mode=0o700)
                env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(home),
                       "XDG_CONFIG_HOME": str(home), "MCP_ADS_HOME": str(home),
                       "PYTHONPATH": pythonpath, "PYTHONDONTWRITEBYTECODE": "1",
                       "PYTHONUNBUFFERED": "1", "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring"}
                transport = await stack.enter_async_context(stdio_client(
                    StdioServerParameters(command=command, args=args, env=env, cwd=str(home))))
                session = await stack.enter_async_context(ClientSession(*transport))
                await session.initialize()
                tools = await all_tools(session)
                available = {t.name for t in tools}
                if selected is not None and not selected <= available:
                    raise RuntimeError(f"{name}: missing selected tools {sorted(selected-available)}")
                count = 0
                for tool in tools:
                    if selected is not None and tool.name not in selected:
                        continue
                    public_name = tool.name if name == "agent" else f"{name}_{tool.name}"
                    if public_name in routes:
                        raise RuntimeError("DUPLICATE_TOOL")
                    routes[public_name] = session, tool.name
                    catalog.append(tool.model_copy(update={"name": public_name}))
                    count += 1
                if not count:
                    raise RuntimeError(f"{name}: no tools")
                counts[name] = {"upstream": len(tools), "exposed": count}
            print(f"MARKETING_QA_CATALOG {counts}", file=sys.stderr, flush=True)

            @server.list_tools()
            async def list_tools():
                return catalog

            @server.call_tool()
            async def call_tool(name: str, arguments: dict):
                if name not in routes:
                    return types.CallToolResult(isError=True, content=[
                        types.TextContent(type="text", text="UNKNOWN_OR_DISABLED_TOOL")])
                session, original = routes[name]
                return await session.call_tool(original, arguments or {})

            async with stdio_server() as (read, write):
                await server.run(read, write, server.create_initialization_options())

if __name__ == "__main__":
    asyncio.run(run())
