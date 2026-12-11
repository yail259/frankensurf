"""The optional Clearcote plugin (contrib/frankensurf-clearcote), with the clearcote SDK faked:
it runs only once trusted, starts one browser per session on first use, closes it with the
session, and reports page walls the way Core's own browsers do. The real Clearcote never runs here."""
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from frankensurf import Runtime, plugin_admin
from frankensurf.plugin_catalog import ENTRY_POINT_GROUPS, build_plugin_catalog

PLUGIN = Path(__file__).resolve().parents[1] / "contrib/frankensurf-clearcote/src"
PAGE = "<html><head><title>Lamp</title></head><body>" + "<p>A brass desk lamp, $49.</p>" * 20 + "</body></html>"


class EntryPoint:
    def __init__(self, value):
        self.group = ENTRY_POINT_GROUPS["provider"]
        self.name = "clearcote"
        self.dist = SimpleNamespace(name="frankensurf-clearcote", version="0.1.0")
        self.value = value

    def load(self):
        return self.value


@pytest.fixture
def world(monkeypatch):
    """A fake clearcote SDK that records what the plugin does."""
    state = SimpleNamespace(launches=[], visits=[], pages_closed=0, browser_closed=0, status=200)

    class Page:
        url = ""

        async def goto(self, url, **options):
            state.visits.append(url)
            self.url = url
            return SimpleNamespace(status=state.status, headers={"content-type": "text/html"})

        async def wait_for_timeout(self, ms):
            pass

        async def content(self):
            return PAGE

        async def close(self):
            state.pages_closed += 1

    class Browser:
        connected = True

        def is_connected(self):
            return self.connected

        async def new_page(self):
            return Page()

        async def close(self):
            self.connected = False
            state.browser_closed += 1

    async def launch(**options):
        state.launches.append(options)
        return Browser()

    clearcote = ModuleType("clearcote")
    async_api = ModuleType("clearcote.async_api")
    async_api.launch = launch
    clearcote.async_api = async_api
    monkeypatch.setitem(sys.modules, "clearcote", clearcote)
    monkeypatch.setitem(sys.modules, "clearcote.async_api", async_api)
    monkeypatch.setenv("FRANKENSURF_CLEARCOTE_HEADLESS", "1")
    monkeypatch.delenv("FRANKENSURF_CLEARCOTE_HEADED", raising=False)
    monkeypatch.delenv("FRANKENSURF_CLEARCOTE_FINGERPRINT", raising=False)
    monkeypatch.syspath_prepend(str(PLUGIN))
    sys.modules.pop("frankensurf_clearcote", None)
    import frankensurf_clearcote
    state.entry_points = [EntryPoint(frankensurf_clearcote.ClearcoteBrowser)]
    return state


def trusted(tmp_path, world):
    trust = tmp_path / "config" / "plugins.json"
    plugin_admin.change("trust", "provider", "clearcote", "frankensurf-clearcote", path=trust)
    return build_plugin_catalog(config_path=trust, entry_points=world.entry_points)


def test_it_loads_only_once_trusted(tmp_path, world):
    trust = tmp_path / "config" / "plugins.json"
    before = plugin_admin.status(trust, entry_points=world.entry_points)
    assert before["loaded"] == [] and before["rejected"][0]["code"] == "PLUGIN_NOT_TRUSTED"
    assert before["rejected"][0]["hint"].endswith("frankensurf plugins trust provider clearcote frankensurf-clearcote")
    plugin_admin.change("trust", "provider", "clearcote", "frankensurf-clearcote", path=trust)
    after = plugin_admin.status(trust, entry_points=world.entry_points)
    assert [item["id"] for item in after["loaded"]] == ["clearcote"] and after["rejected"] == []


async def test_one_browser_per_session_closed_with_it(tmp_path, world):
    async with Runtime(tmp_path / "state", plugin_catalog=trusted(tmp_path, world)) as web:
        assert world.launches == []  # nothing starts until a read routes to it
        first = await web.read("https://shop.example.com/lamp", provider="clearcote")
        second = await web.read("https://shop.example.com/lamp-2", provider="clearcote")
    for result in (first, second):
        assert result["receipt"]["status"] == "observed" and result["receipt"]["method"] == "clearcote"
        assert "brass desk lamp" in result["text"]
    assert len(world.launches) == 1 and world.launches[0]["headless"] is True
    assert "fingerprint" not in world.launches[0]  # Clearcote picks the identity unless a seed is set
    assert world.visits == ["https://shop.example.com/lamp", "https://shop.example.com/lamp-2"]
    assert world.pages_closed == 2 and world.browser_closed == 1


async def test_a_seed_keeps_one_identity(tmp_path, world, monkeypatch):
    monkeypatch.setenv("FRANKENSURF_CLEARCOTE_FINGERPRINT", "desk-7")
    async with Runtime(tmp_path / "state", plugin_catalog=trusted(tmp_path, world)) as web:
        await web.read("https://shop.example.com/lamp", provider="clearcote")
    assert world.launches[0]["fingerprint"] == "desk-7"


async def test_a_wall_is_a_failure_not_a_page(tmp_path, world):
    world.status = 403
    async with Runtime(tmp_path / "state", plugin_catalog=trusted(tmp_path, world)) as web:
        result = await web.read("https://shop.example.com/lamp", provider="clearcote")
    receipt = result["receipt"]
    assert receipt["status"] == "failed" and "BLOCKED" in str(receipt)
    assert world.pages_closed == 1


def test_unavailable_without_clearcote(world, monkeypatch):
    monkeypatch.setitem(sys.modules, "clearcote.async_api", None)
    import frankensurf_clearcote
    assert frankensurf_clearcote.ClearcoteBrowser().available(None) is False
