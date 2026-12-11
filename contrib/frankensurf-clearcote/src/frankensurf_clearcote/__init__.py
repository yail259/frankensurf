"""Clearcote as a Frankensurf provider plugin.

Clearcote is Clearcote Labs' open-source anti-fingerprint Chromium. Its SDK downloads the browser
from the project's GitHub releases the first time it launches and checks its SHA-256, so this
plugin is never part of Frankensurf itself: you install it, then trust it by name, and only then
does it run.

  pip install "frankensurf-clearcote @ git+https://github.com/yail259/frankensurf#subdirectory=contrib/frankensurf-clearcote"
  frankensurf plugins trust provider clearcote frankensurf-clearcote

One Clearcote browser is started on the first read of a session and reused for the rest of it; each
read gets a fresh page. Frankensurf judges what comes back (challenge pages, empty shells, results
that never loaded), so this only loads the page and returns it.

  FRANKENSURF_CLEARCOTE_HEADLESS=1       run without a window (the default on Linux with no display)
  FRANKENSURF_CLEARCOTE_HEADED=1         always show the window
  FRANKENSURF_CLEARCOTE_FINGERPRINT=seed keep one browser identity across sessions
"""
import asyncio
import os
import sys

from frankensurf.providers import ProviderManifest
from frankensurf.runtime import WebFailure


class ClearcoteBrowser:
    manifest = ProviderManifest(
        "clearcote", "0.1.0",          # the ID must match the entry point name in pyproject.toml
        rendering=True,                # a real browser: it can satisfy render=True
        requires_local_browser=True,   # off when allow_local_browser=False
    )

    def available(self, configured):
        # Unavailable means skipped, never failed.
        try:
            from clearcote.async_api import launch  # noqa: F401
        except ImportError:
            return False
        return True

    async def start(self):
        # Nothing launches here: a session that never routes to Clearcote never starts it.
        self.launching = asyncio.Lock()
        self.browser = None

    def headless(self):
        if os.environ.get("FRANKENSURF_CLEARCOTE_HEADED") == "1":
            return False
        if os.environ.get("FRANKENSURF_CLEARCOTE_HEADLESS") == "1":
            return True
        return sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

    def launch_options(self):
        options = {"headless": self.headless()}
        seed = os.environ.get("FRANKENSURF_CLEARCOTE_FINGERPRINT")
        if seed:
            options["fingerprint"] = seed
        # Chromium's sandbox refuses to start as root, which is how most containers run.
        if sys.platform.startswith("linux") and os.geteuid() == 0:
            options["args"] = ["--no-sandbox"]
        return options

    async def ready(self):
        if getattr(self, "launching", None) is None:
            await self.start()
        async with self.launching:
            if self.browser is not None and self.browser.is_connected():
                return self.browser
            await self.shutdown()
            from clearcote.async_api import launch
            try:
                self.browser = await launch(**self.launch_options())
            except Exception as error:
                await self.shutdown()
                # Only the error's type: its text could carry a download URL or a local path.
                raise WebFailure("PROVIDER_UNAVAILABLE", f"Clearcote did not start ({type(error).__name__})") from None
            return self.browser

    async def acquire(self, request, services):
        if not self.available(None):
            raise WebFailure("PROVIDER_UNAVAILABLE", "install frankensurf-clearcote with its dependencies first")
        # What the page's status means, as Core reads it for its own browsers: a wall makes
        # Frankensurf climb to the next tool, not-found ends the read.
        page_failures = {401: "AUTH_REQUIRED", 403: "BLOCKED", 404: "NOT_FOUND", 410: "NOT_FOUND",
                         429: "RATE_LIMITED"}
        browser = await self.ready()
        timeout_ms = int(min(request.policy.unblocker_timeout_seconds, 60) * 1000)
        # The SDK's new_page carries the window size that matches the browser's identity.
        page = await browser.new_page()
        try:
            try:
                response = await page.goto(request.url, wait_until="domcontentloaded", timeout=timeout_ms)
                # Let scripted results land before the page is judged.
                await page.wait_for_timeout(2500)
                html = await page.content()
            except Exception as error:
                code = "TIMEOUT" if "Timeout" in type(error).__name__ else "PROVIDER_DOWN"
                raise WebFailure(code, f"Clearcote could not load the page ({type(error).__name__})") from None
            status = response.status if response else 200
            if status in page_failures or status >= 500:
                raise WebFailure(page_failures.get(status, "PROVIDER_DOWN"), f"page answered {status}", status)
            return {"url": page.url or request.url, "content": html, "raw": html.encode(),
                    "content_type": "text/html", "http_status": status,
                    "headers": dict(response.headers) if response else {}, "cost_usd": 0.0}
        finally:
            try:
                await page.close()  # browser.new_page() gave it its own context, which closes with it
            except Exception:
                pass

    async def shutdown(self):
        browser = getattr(self, "browser", None)
        self.browser = None
        if browser is not None:
            try:
                await browser.close()  # also stops the Playwright driver the SDK started for it
            except Exception:
                pass

    async def aclose(self):
        await self.shutdown()
