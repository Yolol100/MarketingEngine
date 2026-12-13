# Webactueel MarketingEngine — Master Quality Check

Goal: one compact, fast, reliable and maintainable integration. Google Marketing Agent is the primary implementation; MCP Ads and Google Ecommerce MCP provide complementary functionality.

Inspect the exact GitHub revision and actual NovaCloud runtime. Use the authorized Webactueel workflow, GitHub and NovaCloud Commander. Compare architecture, source pins, licenses, dependencies, tool schemas, semantic overlaps, routing, errors, process lifecycle, and build reproducibility with the official MCP specification, Docker build best practices and GitHub required checks. Measure local startup, response latency, memory and image size. Keep the smallest tested implementation, not a new framework. Fix evidenced defects, verify affected behavior, and run relevant regression and negative tests. Preserve original source/license notices, permissions, branch protection, and customer data. No credentials, provider requests, live writes, production changes, or budget changes without independent authorization. Offline test success is not live acceptance. Report only actual evidence and remaining blockers.

References: https://modelcontextprotocol.io/specification/2025-11-25/server/tools
https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle
https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
https://docs.docker.com/build/building/best-practices/
https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks
