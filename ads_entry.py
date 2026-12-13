"""Launch the selected Google modules and classify known authentication failures.

Upstream functions and signatures remain unchanged. Do not disclose unknown
exception details or transform unrelated errors into authorization failures.
"""
import asyncio
from functools import wraps

from tools import (google_ads, google_ads_advanced, google_ads_conversions,
                   google_ads_management, google_ads_negatives, ga4, gsc, gtm)
from mcp_instance import mcp
from mcp.server.mcpserver.exceptions import ToolError

AUTH_READS = (
    "google_ads_audience_segments",
    "google_ads_bid_modifiers",
    "google_ads_performance_max_asset_groups",
    "google_ads_ad_schedule_report",
    "google_ads_experiments",
    "google_ads_smart_bidding_report",
    "google_ads_shopping_product_groups",
    "google_ads_dynamic_search_targets",
    "google_ads_brand_safety_exclusions",
)

def with_auth_error(fn):
    @wraps(fn)
    def read(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except RuntimeError as exc:
            if str(exc).startswith("Google Ads account not connected."):
                raise ToolError("GOOGLE_ADS_AUTH_REQUIRED: Google Ads account not connected.") from None
            raise
    return read

def main():
    for name in AUTH_READS:
        original = getattr(google_ads_advanced, name)
        mcp.remove_tool(name)
        mcp.add_tool(with_auth_error(original), name=name)
    asyncio.run(mcp.run_stdio_async())

if __name__ == "__main__":
    main()
