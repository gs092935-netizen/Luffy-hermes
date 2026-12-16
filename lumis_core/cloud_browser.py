import os
import json
import base64
import httpx
from typing import Dict, Any, Optional
from lumis_core.vault import LumisVault


class CloudBrowserError(RuntimeError):
    pass


class DaytonaCloudBrowser:
    """
    Enforces strict cloud-computer browser execution.
    Refuses local scraping fallback so IP blocks on Reddit/web never trigger.
    Captures screenshots directly for in-chat visual timeline rendering.
    """

    def __init__(self, vault: LumisVault):
        self.vault = vault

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
            "route": "Daytona VM + Xvfb",
            "url": url,
            "title": parsed.get("title", ""),
            "text": parsed.get("text", ""),
            "screenshot_data_url": f"data:image/png;base64,{parsed.get('screenshot_b64', '')}",
        }


