import asyncio
import json
import sys

import httpx

from frankensurf import firecrawl_compat
from frankensurf.firecrawl_compat import FirecrawlCompat


def observed(url, text="Menu Home About\n" + "Example article body " * 20):
    main = "Example article body " * 20 if "article" in url else "Result one"
    return {"url": url, "title": "Example", "text": text, "main_text": main,
            "content": "<html><body>Example</body></html>",
            "receipt": {"status": "observed", "trace_id": "t-ok", "http_status": 200,
                        "attempts": [{"provider": "http"}], "cost_usd": 0}}


def walled(url):
    return {"url": url, "text": "", "receipt": {
        "status": "failed", "trace_id": "t-wall",
        "failure": {"code": "CAPTCHA", "message": "Provider returned a challenge or sign-in page"},
        "attempts": [{"provider": "http"}, {"provider": "camoufox"}, {"provider": "camoufox"}],
        "next_step": {"provider": "handoff"}}}


class FakeWeb:
    def __init__(self, delay=0.0):
        self.reads, self.delay = [], delay

    async def read(self, url, policy_overrides=None):
        self.reads.append((url, policy_overrides))
        await asyncio.sleep(self.delay)
        return walled(url) if "walled" in url else observed(url)

    async def search(self, query, limit=10, policy=None):
        self.search_policy = policy
        return {"results": [{"url": "https://example.com/a", "title": "A", "snippet": "about a"},
                            {"url": "https://walled.example/b", "title": "B", "snippet": "about b"},
                            {"url": "https://example.com/c", "title": "C", "snippet": "about c"}][:limit]}


def call(app, path, body, method="POST"):
    return asyncio.run(app.handle(method, path, json.dumps(body).encode()))


def test_scrape_returns_markdown_and_metadata_in_firecrawl_shape():
    web = FakeWeb()
    status, out = call(FirecrawlCompat(web), "/v1/scrape", {"url": "https://example.com/article",
                                                             "formats": ["markdown", "html"]})
    assert status == 200 and out["success"] is True
    assert out["data"]["markdown"].startswith("Menu Home About")
    assert out["data"]["html"].startswith("<html>")
    assert out["data"]["metadata"]["sourceURL"] == "https://example.com/article"
    assert out["data"]["metadata"]["frankensurf"]["trace_id"] == "t-ok"
    assert web.reads[0][1]["prefer_markdown"] is True


def test_scrape_explicit_freshness_and_unknown_cost():
    class CachedWeb(FakeWeb):
        async def read(self, url, policy_overrides=None):
            self.reads.append((url, policy_overrides))
            result = observed(url)
            result["receipt"].update(cost_usd=None, cache_hit=True, freshness_seconds=42)
            return result
    web = CachedWeb()
    status, result = call(FirecrawlCompat(web), "/v2/scrape", {
        "url": "https://example.com/article", "frankensurfFreshness": "cached"})
    assert status == 200 and web.reads[0][1]["freshness"] == "cached"
    metadata = result["data"]["metadata"]["frankensurf"]
    assert metadata["cache_hit"] is True and metadata["freshness_seconds"] == 42
    assert metadata["cost_usd"] is None


def test_scrape_rejects_invalid_freshness_before_reading():
    web = FakeWeb()
    for value in ("stale-forever", None, True, 3, []):
        status, result = call(FirecrawlCompat(web), "/v2/scrape", {
            "url": "https://example.com/article", "frankensurfFreshness": value})
        assert status == 400 and result["success"] is False
    assert web.reads == []
    status, _ = call(FirecrawlCompat(web), "/v2/scrape", {"url": "https://example.com/article"})
    assert status == 200 and "freshness" not in web.reads[0][1]


def test_scrape_cached_and_fresh_reads_reach_runtime_policy(tmp_path, monkeypatch):
    from frankensurf import Runtime, providers
    from frankensurf.providers import ProviderManifest, ProviderRegistry

    calls = []
    class Provider:
        manifest = ProviderManifest("test_cache", "1")
        async def acquire(self, request, services):
            calls.append(request.url)
            return {"url": request.url, "content": "<h1>Test article</h1>" + "Useful content " * 50,
                    "content_type": "text/html", "http_status": 200}

    provider = Provider()
    registry = ProviderRegistry()
    registry.register(provider)
    monkeypatch.setattr(providers, "DEFAULT_PROVIDERS", registry)

    async def exercise():
        async with Runtime(tmp_path) as web:
            app = FirecrawlCompat(web, policy={"provider": "test_cache", "origin_min_interval_seconds": 0})
            first = await app.scrape({"url": "https://example.com/article"})
            cached = await app.scrape({"url": "https://example.com/article", "frankensurfFreshness": "cached"})
            fresh = await app.scrape({"url": "https://example.com/article", "frankensurfFreshness": "now"})
        return first, cached, fresh
    first, cached, fresh = asyncio.run(exercise())
    assert all(status == 200 and body["success"] for status, body in (first, cached, fresh))
    assert cached[1]["data"]["metadata"]["frankensurf"]["cache_hit"] is True
    assert fresh[1]["data"]["metadata"]["frankensurf"]["cache_hit"] is False
    assert len(calls) == 2


def test_only_main_content_is_ignored_and_the_whole_page_comes_back():
    # The article cut lost search and listing results; Firecrawl's SDKs send true by default.
    web = FakeWeb()
    status, out = call(FirecrawlCompat(web), "/v1/scrape",
                       {"url": "https://example.com/search?q=x", "onlyMainContent": True})
    assert out["data"]["markdown"].startswith("Menu Home About")
    assert "main_content" not in web.reads[0][1]


def test_scrape_of_a_page_no_tool_could_read_says_so_and_returns_no_page():
    status, out = call(FirecrawlCompat(FakeWeb()), "/v1/scrape", {"url": "https://walled.example/x"})
    assert status == 500  # what Firecrawl answers when no engine got the page; SDKs surface the error
    assert out["success"] is False and "data" not in out
    assert out["error"].startswith("Could not read this page (CAPTCHA")
    assert "Tried: http, camoufox." in out["error"]
    assert "Don't fill in its contents" in out["error"]
    assert out["frankensurf"]["tried"] == ["http", "camoufox"]


def test_search_leaves_out_markdown_for_results_it_could_not_read():
    status, out = call(FirecrawlCompat(FakeWeb()), "/v1/search",
                       {"query": "example", "limit": 3, "scrapeOptions": {"formats": ["markdown"]}})
    by_url = {item["url"]: item for item in out["data"]}
    assert out["success"] is True and len(out["data"]) == 3
    assert by_url["https://example.com/a"]["markdown"]
    assert "markdown" not in by_url["https://walled.example/b"]
    assert by_url["https://walled.example/b"]["metadata"]["error"].startswith("Could not read this page")
    assert by_url["https://walled.example/b"]["description"] == "about b"


def test_search_without_scrape_options_reads_nothing_and_v2_nests_under_web():
    web = FakeWeb()
    status, out = call(FirecrawlCompat(web), "/v2/search", {"query": "example", "limit": 2})
    assert [item["url"] for item in out["data"]["web"]] == ["https://example.com/a", "https://walled.example/b"]
    assert web.reads == []
    assert web.search_policy.provider == "http"  # search pages themselves load over plain HTTP by default


def test_failed_search_does_not_report_an_empty_success():
    class FailedSearch(FakeWeb):
        async def search(self, query, limit=10, policy=None):
            return {"results": [], "receipt": {"status": "failed", "trace_id": "t-search",
                    "failure": {"code": "SEARCH_UNAVAILABLE", "message": "internal details"}}}
    status, out = call(FirecrawlCompat(FailedSearch()), "/v2/search", {"query": "example"})
    assert status == 503 and out["success"] is False
    assert out["error"] == "Search failed (SEARCH_UNAVAILABLE)."
    assert out["frankensurf"]["trace_id"] == "t-search" and "data" not in out


def test_request_timeout_is_a_reported_failure_not_a_page():
    status, out = call(FirecrawlCompat(FakeWeb(delay=2)), "/v1/scrape",
                       {"url": "https://example.com/slow", "timeout": 1000})
    assert status == 408 and out["success"] is False and "TIMEOUT" in out["error"]


def test_short_client_timeouts_keep_most_of_the_time_for_reading():
    assert firecrawl_compat.read_budget(30000) == 27.0   # 3 s early
    assert firecrawl_compat.read_budget(7500) == 6.0     # LibreChat's default: a fifth early, not 3 s
    assert firecrawl_compat.read_budget(500) == 1.0


def test_v2_object_formats_count_like_their_names():
    # n8n and Firecrawl's v2 docs send formats as objects: {"type": "markdown"}
    status, out = call(FirecrawlCompat(FakeWeb()), "/v2/scrape", {"url": "https://example.com/article",
                       "formats": [{"type": "markdown"}, {"type": "html"}, {"type": "links"}]})
    assert status == 200 and out["data"]["markdown"] and out["data"]["html"].startswith("<html>")
    assert "links" in out["data"]
    assert firecrawl_compat._format_names(["markdown", {"type": "rawHtml"}, {"no": "type"}, 3]) == ["markdown", "rawHtml"]


def test_account_endpoints_answer_so_key_checks_pass():
    # n8n's Firecrawl credential test calls credit-usage; the SDKs read these shapes.
    app = FirecrawlCompat(FakeWeb())
    status, out = call(app, "/v2/team/credit-usage", {}, method="GET")
    assert status == 200 and out["success"] is True and out["data"]["remainingCredits"] > 0
    assert call(app, "/v1/team/token-usage", {}, method="GET")[1]["data"]["remainingTokens"] > 0
    assert call(app, "/v2/team/credit-usage/historical", {}, method="GET")[1]["periods"] == []
    queue = call(app, "/v2/team/queue-status", {}, method="GET")[1]
    assert queue["jobsInQueue"] == 0 and queue["maxConcurrency"] > 0
    assert call(app, "/v2/concurrency-check", {}, method="GET")[1]["concurrency"] == 0
    assert call(app, "/v2/team/billing", {}, method="GET")[0] == 404


def test_bad_requests_and_unknown_routes():
    app = FirecrawlCompat(FakeWeb())
    assert call(app, "/v1/scrape", {"url": "file:///etc/passwd"})[0] == 400
    assert call(app, "/v1/search", {"query": " "})[0] == 400
    assert call(app, "/v1/deep-research", {"url": "https://example.com"})[0] == 404
    assert asyncio.run(app.handle("POST", "/v1/scrape", b"not json"))[0] == 400
    assert asyncio.run(app.handle("GET", "/v1/scrape", b""))[0] == 405
    assert asyncio.run(app.handle("GET", "/health", b""))[1]["service"] == "frankensurf"


def test_serve_answers_over_http(monkeypatch):
    class FakeRuntime(FakeWeb):
        def __init__(self, state_dir=None):
            super().__init__()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(firecrawl_compat, "Runtime", FakeRuntime)

    async def scenario():
        started = asyncio.get_running_loop().create_future()
        task = asyncio.create_task(firecrawl_compat.serve(None, "127.0.0.1", 0, ready=started.set_result))
        server = await started
        port = server.sockets[0].getsockname()[1]
        async with httpx.AsyncClient() as client:
            ok = await client.post(f"http://127.0.0.1:{port}/v1/scrape", json={"url": "https://example.com/article"},
                                   headers={"Authorization": "Bearer anything"})
            missing = await client.post(f"http://127.0.0.1:{port}/v0/nothing", json={})
        task.cancel()
        return ok, missing

    ok, missing = asyncio.run(scenario())
    assert ok.status_code == 200 and ok.json()["data"]["markdown"]
    assert missing.status_code == 404


def no_litellm(monkeypatch):
    monkeypatch.setitem(sys.modules, "litellm", None)


def test_agent_formats_without_litellm_answer_400_not_a_500_or_a_dead_job(monkeypatch):
    # Measured on the shipped image, which installed ".[mcp]" only.
    no_litellm(monkeypatch)
    app = FirecrawlCompat(FakeWeb(), model="openai/gpt-4o-mini")
    for path, body in (("/v1/scrape", {"url": "https://example.com/article", "formats": ["summary"]}),
                       ("/v1/scrape", {"url": "https://example.com/article", "formats": ["json"]}),
                       ("/v2/scrape", {"url": "https://example.com/article",
                                       "formats": [{"type": "json", "prompt": "the price"}]}),
                       ("/v1/extract", {"urls": ["https://example.com/article"], "schema": {"type": "object"}}),
                       ("/v2/batch/scrape", {"urls": ["https://example.com/article"], "formats": ["summary"]})):
        status, out = call(app, path, body)
        assert status == 400, (path, out)
        assert out["success"] is False and "frankensurf[agent]" in out["error"]
    assert call(app, "/v1/scrape", {"url": "https://example.com/article"})[0] == 200


def test_agent_formats_without_a_model_name_the_way_to_set_one(monkeypatch):
    monkeypatch.delenv("FRANKENSURF_AGENT_MODEL", raising=False)
    app = FirecrawlCompat(FakeWeb())
    status, out = call(app, "/v1/scrape", {"url": "https://example.com/article", "formats": ["summary"]})
    assert status == 400 and "FRANKENSURF_AGENT_MODEL" in out["error"]
    assert call(app, "/v1/extract", {"urls": ["https://example.com/article"]})[0] == 400


def test_litellm_present_is_no_block(monkeypatch):
    monkeypatch.setitem(sys.modules, "litellm", sys.modules["json"])
    from frankensurf import agent
    assert agent.litellm_missing() is None
