"""OPTIONAL: short natural-language explanations from any OpenAI-compatible chat API.

The project works completely without this. It is only used when LLM_ENABLED=true and an
API key/model are configured. Any failure returns None, so recommendations never break.
"""
import logging

import requests

from .config import settings

log = logging.getLogger("repolens.llm")


class LLMHelper:
    @property
    def enabled(self) -> bool:
        return bool(settings.LLM_ENABLED and settings.LLM_API_URL and settings.LLM_MODEL)

    def summarize(self, profile: dict, rec: dict):
        if not self.enabled:
            return None
        prompt = (
            f"A {profile['experience_level']} developer knows: {', '.join(profile['skills'])}.\n"
            f"GitHub issue: \"{rec['issue_title']}\" in {rec['repo_full_name']} "
            f"(difficulty {rec['difficulty']}, skills to learn: {', '.join(rec['skills_to_learn']) or 'none'}).\n"
            "In 2 short sentences explain why this issue suits them and suggest a first step."
        )
        headers = {"Content-Type": "application/json"}
        if settings.LLM_API_KEY:
            headers["Authorization"] = f"Bearer {settings.LLM_API_KEY}"
        try:
            resp = requests.post(
                settings.LLM_API_URL, headers=headers, timeout=20,
                json={"model": settings.LLM_MODEL, "max_tokens": 120,
                      "messages": [{"role": "user", "content": prompt}]},
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
        except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
            log.warning("LLM call failed, continuing without AI summary: %s", exc)
            return None

    def chat(self, system: str, user: str, max_tokens: int = 300):
        """Generic single-turn call used by the agents. Returns the reply text, or None when disabled / on any failure."""
        if not self.enabled:
            return None
        headers = {"Content-Type": "application/json"}
        if settings.LLM_API_KEY:
            headers["Authorization"] = f"Bearer {settings.LLM_API_KEY}"
        try:
            resp = requests.post(
                settings.LLM_API_URL, headers=headers, timeout=30,
                json={"model": settings.LLM_MODEL, "max_tokens": max_tokens, "temperature": 0.2,
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
        except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
            log.warning("LLM call failed, the agent continues without it: %s", exc)
            return None

