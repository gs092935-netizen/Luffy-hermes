import os
import json
import base64
import httpx
from typing import Dict, Any, Optional
from lumis_core.vault import LumisVault


class CloudBrowserError(RuntimeError):
    pass


STEEL_API_BASE = (os.getenv("STEEL_API_BASE") or "https://api.steel.dev").rstrip("/")


class SteelCloudBrowser:
    """
    Primary browser engine: a real Chromium in Steel's cloud (no egress whitelist,
    unlike the Daytona sandbox). Playwright attaches over CDP, so no browser
    binaries are installed in this container.

    Login persistence: set STEEL_PROFILE_ID (or persist a profile once with
    STEEL_PERSIST_PROFILE=1 and store the profileId Steel returns) so every
    session starts from the same saved cookies/storage.
    """

    route = "Steel Cloud Browser"

    def __init__(self, vault: LumisVault):
        self.vault = vault

    def _api_key(self) -> str:
        key = (
            self.vault.get_secret("STEEL_API_KEY")
            or os.getenv("STEEL_API_KEY")
            or ""
        ).strip()
        if not key:
            raise CloudBrowserError(
                "Steel API key missing. Add STEEL_API_KEY in Render env or Lumis Settings."
            )
        return key

    @property
    def available(self) -> bool:
        try:
            self._api_key()
            return True
        except Exception:
            return False

    def _profile_id(self) -> Optional[str]:
        pid = (
            self.vault.get_secret("STEEL_PROFILE_ID")
            or os.getenv("STEEL_PROFILE_ID")
            or ""
        ).strip()
        return pid or None

    def _session_payload(self, wait_ms: int) -> Dict[str, Any]:
        # Launch plan caps a session at 15 minutes; keep it short and honest.
        timeout_ms = max(60000, min(900000, int(wait_ms) + 60000))
        payload: Dict[str, Any] = {
            "timeout": timeout_ms,
            "headless": True,
            "blockAds": True,
            "inactivityTimeout": max(30000, int(wait_ms) + 30000),
        }
        profile_id = self._profile_id()
        if profile_id:
            payload["profileId"] = profile_id
            payload["persistProfile"] = True
        elif os.getenv("STEEL_PERSIST_PROFILE", "").strip() in ("1", "true", "yes"):
            payload["persistProfile"] = True
        # CAPTCHA solving needs a verified Launch account ($10 paid credits),
        # so it stays off unless explicitly asked for.
        if os.getenv("STEEL_SOLVE_CAPTCHA", "").strip() in ("1", "true", "yes"):
            payload["solveCaptcha"] = True
        return payload

    async def browse_and_capture(
        self,
        url: str,
        wait_ms: int = 2500,
        extract_text: bool = True,
    ) -> Dict[str, Any]:
        """
        Opens the URL in a Steel session, returns page text plus a base64 PNG
        screenshot, and releases the session (profile saved if enabled).
        """
        api_key = self._api_key()
        headers = {"steel-api-key": api_key, "Content-Type": "application/json"}
        session: Dict[str, Any] = {}
        title = ""
        text = ""
        png_bytes = b""

        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    f"{STEEL_API_BASE}/v1/sessions",
                    headers=headers,
                    json=self._session_payload(wait_ms),
                )
                if resp.status_code >= 400:
                    raise CloudBrowserError(
                        f"Steel session create failed ({resp.status_code}): {resp.text[:300]}"
                    )
                session = resp.json()

            ws_url = session.get("websocketUrl") or session.get("websocket_url")
            if not ws_url:
                raise CloudBrowserError("Steel returned no websocketUrl for the session.")

            from playwright.async_api import async_playwright

            async with async_playwright() as p:
                browser = await p.chromium.connect_over_cdp(ws_url)
                try:
                    context = browser.contexts[0] if browser.contexts else await browser.new_context()
                    page = context.pages[0] if context.pages else await context.new_page()
                    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    await page.wait_for_timeout(int(wait_ms))
                    title = await page.title()
                    if extract_text:
                        try:
                            text = await page.inner_text("body")
                        except Exception:
                            text = await page.content()
                    png_bytes = await page.screenshot(type="png", full_page=False)
                finally:
                    try:
                        await browser.close()
                    except Exception:
                        pass
        finally:
            session_id = session.get("id")
            if session_id:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        await client.post(
                            f"{STEEL_API_BASE}/v1/sessions/{session_id}/release",
                            headers=headers,
                        )
                except Exception:
                    pass

        result = {
            "ok": True,
            "route": self.route,
            "url": url,
            "title": title,
            "text": text[:12000],
            "screenshot_data_url": f"data:image/png;base64,{base64.b64encode(png_bytes).decode('utf-8')}",
            "session_id": session.get("id", ""),
            "session_viewer_url": session.get("sessionViewerUrl") or session.get("session_viewer_url", ""),
        }
        profile_id = session.get("profileId") or session.get("profile_id")
        if profile_id:
            result["profile_id"] = profile_id
        return result


class DaytonaSandboxBrowser:
    """
    Fallback browser engine: headful Chromium inside a Daytona sandbox.
    Daytona's egress is whitelisted (Google/Reddit/Wikipedia blocked), so this
    only runs when Steel is unavailable or fails.
    """

    route = "Daytona VM + Xvfb"

    def __init__(self, vault: LumisVault):
        self.vault = vault

    @property
    def available(self) -> bool:
        try:
            self._get_daytona_config()
            return True
        except Exception:
            return False

    def _get_daytona_config(self) -> Dict[str, str]:
        api_key = self.vault.get_secret("DAYTONA_API_KEY")
        api_url = (
            self.vault.get_secret("DAYTONA_API_URL")
            or os.getenv("DAYTONA_API_URL")
            or "https://app.daytona.io/api"
        ).rstrip("/")
        workspace_id = self.vault.get_secret("DAYTONA_WORKSPACE_ID") or ""
        if not api_key:
            raise CloudBrowserError(
                "Daytona API key missing in Vault. Add DAYTONA_API_KEY in Lumis Settings first."
            )
        return {
            "api_key": api_key,
            "api_url": api_url,
            "workspace_id": workspace_id,
        }

    async def browse_and_capture(
        self,
        url: str,
        wait_ms: int = 2500,
        extract_text: bool = True,
    ) -> Dict[str, Any]:
        """
        Runs a headful Chromium session inside Daytona Xvfb (:99) and returns
        both clean page text and a base64 PNG screenshot for the chat UI.
        """
        cfg = self._get_daytona_config()

        # Remote Playwright runner executed inside the Daytona sandbox
        remote_script = f"""
import asyncio, base64, json
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"]
        )
        context = await browser.new_context(
            viewport={{"width": 1280, "height": 800}},
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        page = await context.new_page()
        await page.goto({json.dumps(url)}, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout({int(wait_ms)})
        title = await page.title()
        text = await page.inner_text("body") if {bool(extract_text)} else ""
        png_bytes = await page.screenshot(type="png", full_page=False)
        await browser.close()
        print(json.dumps({{
            "title": title,
            "text": text[:12000],
            "screenshot_b64": base64.b64encode(png_bytes).decode("utf-8")
        }}))

asyncio.run(main())
"""

        headers = {
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        }
        exec_payload = {
            "command": f"(pgrep -x Xvfb >/dev/null || (Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &)); sleep 1; DISPLAY=:99 python3 -c {json.dumps(remote_script)}",
        }

        target_url = f"{cfg['api_url']}/toolbox/{cfg['workspace_id']}/toolbox/process/execute"
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(target_url, headers=headers, json=exec_payload)
            if resp.status_code >= 400:
                raise CloudBrowserError(
                    f"Daytona sandbox execution failed ({resp.status_code}): {resp.text[:300]}"
                )
            raw_out = resp.json().get("result", "")

        parsed = json.loads(raw_out.strip().splitlines()[-1])
        return {
            "ok": True,
            "route": self.route,
            "url": url,
            "title": parsed.get("title", ""),
            "text": parsed.get("text", ""),
            "screenshot_data_url": f"data:image/png;base64,{parsed.get('screenshot_b64', '')}",
        }


class CloudBrowser:
    """
    Browser router: Steel first (unrestricted internet + persistent login),
    Daytona as fallback. Same public method as before, so callers do not change.
    """

    def __init__(self, vault: LumisVault):
        self.vault = vault
        self.steel = SteelCloudBrowser(vault)
        self.daytona = DaytonaSandboxBrowser(vault)

    def _engines(self):
        order = []
        if self.steel.available:
            order.append(self.steel)
        if self.daytona.available:
            order.append(self.daytona)
        return order

    async def browse_and_capture(
        self,
        url: str,
        wait_ms: int = 2500,
        extract_text: bool = True,
    ) -> Dict[str, Any]:
        engines = self._engines()
        if not engines:
            raise CloudBrowserError(
                "No cloud browser configured. Add STEEL_API_KEY (preferred) or DAYTONA_API_KEY."
            )
        errors = []
        for engine in engines:
            try:
                result = await engine.browse_and_capture(
                    url, wait_ms=wait_ms, extract_text=extract_text
                )
                if errors:
                    result["fallback_errors"] = errors
                return result
            except Exception as exc:
                errors.append(f"{engine.route}: {exc}")
        raise CloudBrowserError("All cloud browser engines failed: " + " | ".join(errors))


# bot.py imports DaytonaCloudBrowser and calls browse_and_capture on it. Keep that
# name pointing at the Steel-first router so bot.py needs no change; the Daytona
# engine itself is DaytonaSandboxBrowser above.
DaytonaCloudBrowser = CloudBrowser
