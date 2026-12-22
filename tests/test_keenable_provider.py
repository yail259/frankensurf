import json
import httpx
import pytest

from frankensurf import hosted_providers
from frankensurf.hosted_providers import KeenableTransport, search_url
from frankensurf.providers import ProviderRequest
from frankensurf.runtime import WebPolicy
from frankensurf.search_plugins import DEFAULT_SEARCHES, HostedSearchPlugin


@pytest.mark.asyncio
async def test_keenable_transport_sends_api_key_and_options(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["api_key"] = request.headers.get("X-API-Key")
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Keenable Docs",
                        "url": "https://docs.keenable.ai",
                        "snippet": "Semantic web search for AI agents.",
                    }
                ]
            },
        )

    monkeypatch.setenv("KEENABLE_API_KEY", "kn_test_key")
    monkeypatch.setattr(hosted_providers, "TRANSPORT", httpx.MockTransport(handler))

    transport = KeenableTransport()
    req_url = search_url(
        "keenable_api",
        "agent web search",
        5,
        {"site": "docs.keenable.ai", "exclude_domains": ["example.org"], "recency": "week"},
    )
    page = await transport.acquire(ProviderRequest(url=req_url, policy=WebPolicy()), services=None)

    assert seen["method"] == "POST"
    assert seen["url"] == "https://api.keenable.ai/v1/search"
    assert seen["api_key"] == "kn_test_key"
    assert seen["body"] == {
        "query": "agent web search",
        "max_results": 5,
        "site": "docs.keenable.ai",
        "exclude_domains": ["example.org"],
        "published_after": "7d",
    }
    assert page["cost_usd"] == 0.004


def test_keenable_search_plugin_normalizes_snippets():
    assert any(item["id"] == "keenable" for item in DEFAULT_SEARCHES.inspect())
    plugin = HostedSearchPlugin("keenable", "keenable_api", "keenable_api_key")
    items = plugin._normalize(
        {
            "results": [
                {
                    "title": "Keenable Search",
                    "url": "https://keenable.ai",
                    "snippet": "Ranked results with snippets.",
                    "published_at": "2026-12-19",
                }
            ]
        },
        limit=5,
    )
    assert len(items) == 1
    assert items[0]["title"] == "Keenable Search"
    assert items[0]["url"] == "https://keenable.ai"
    assert items[0]["snippet"] == "Ranked results with snippets."
    assert items[0]["engines"] == ["keenable"]
