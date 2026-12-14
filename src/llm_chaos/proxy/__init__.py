"""OpenAI-compatible gateway proxy that executes api.* faults and serves FCP (LC-016).

See README.md in this folder for the contract.
"""

from llm_chaos.proxy.app import ROUTES, ProxyApp, default_upstream_client
from llm_chaos.proxy.server import Proxy, ProxyConfig, build_proxy, proxy_executors, serve
from llm_chaos.proxy.sse import SseSplitter
from llm_chaos.proxy.table import RuleTable

__all__ = [
    "ROUTES",
    "Proxy",
    "ProxyApp",
    "ProxyConfig",
    "RuleTable",
    "SseSplitter",
    "build_proxy",
    "default_upstream_client",
    "proxy_executors",
    "serve",
]
