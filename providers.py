import httpx
from typing import List, Dict, Any, Optional
from lumis_core.vault import LumisVault


PROVIDER_PRESETS: Dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "together": "https://api.together.xyz/v1",
    "ollama": "http://localhost:11434/v1",
}


class UnifiedModelRouter:
    """
    Executes chat completions across OpenAI, Groq, OpenRouter, Ollama, or Custom URLs.
    Automatically fails over to next configured provider on 429/5xx/timeout errors.
    """

    def __init__(self, vault: LumisVault):
        self.vault = vault

    def _resolve_endpoint(self, profile: Dict[str, Any]) -> tuple[str, str]:
        provider = profile.get("provider", "openai").lower()
        base_url = (profile.get("base_url") or PROVIDER_PRESETS.get(provider) or "").rstrip("/")
        secret_key_name = profile.get("secret_key_name") or f"{provider.upper()}_API_KEY"
        api_key = self.vault.get_secret(secret_key_name) or ("ollama" if provider == "ollama" else "")
        return base_url, api_key

    async def chat_with_fallback(
        self,
        messages: List[Dict[str, str]],
        profiles: List[Dict[str, Any]],
        temperature: float = 0.75,
        timeout: float = 45.0,
    ) -> Dict[str, Any]:
        """
        Tries profiles in priority order. Never surfaces raw rate-limit crashes
        as long as at least one healthy backup profile exists.
        """
        ordered = sorted(
            [p for p in profiles if p.get("enabled", True)],
            key=lambda x: x.get("priority", 100),
        )
        errors: List[str] = []

        async with httpx.AsyncClient(timeout=timeout) as client:
            for profile in ordered:
                base_url, api_key = self._resolve_endpoint(profile)
                model = profile.get("model")
                if not base_url or not model:
                    continue
                if profile.get("provider") != "ollama" and not api_key:
                    continue

                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"

                payload = {
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                }

                try:
                    resp = await client.post(
                        f"{base_url}/chat/completions",
                        headers=headers,
                        json=payload,
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        text = data["choices"][0]["message"]["content"]
                        return {
                            "ok": True,
                            "content": text,
                            "provider": profile.get("provider"),
                            "model": model,
                            "fallback_used": len(errors) > 0,
                        }
                    errors.append(f"{profile.get('provider')}:{model} -> HTTP {resp.status_code}")
                except Exception as exc:
                    errors.append(f"{profile.get('provider')}:{model} -> {type(exc).__name__}")

        return {
            "ok": False,
            "content": "",
            "errors": errors,
        }
