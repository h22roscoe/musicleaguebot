from __future__ import annotations

import logging
import random

import httpx

GIPHY_SEARCH_URL = "https://api.giphy.com/v1/gifs/search"
SEARCH_LIMIT = 25
REQUEST_TIMEOUT_SECONDS = 3.0


def fetch_gif_url(prompt: str, api_key: str | None, logger=None) -> str | None:
    """Return a GIF URL matching ``prompt``, or ``None`` if unavailable.

    Best-effort: searches Giphy for the prompt and picks a random result from
    the first page (rating ``g``). Any failure — missing key, network error,
    timeout, bad response, or no results — yields ``None`` so the caller can
    post without a GIF rather than fail. Never raises.
    """
    log = logger or logging.getLogger(__name__)
    if not api_key or not prompt or not prompt.strip():
        return None

    try:
        response = httpx.get(
            GIPHY_SEARCH_URL,
            params={
                "api_key": api_key,
                "q": prompt.strip()[:50],
                "limit": SEARCH_LIMIT,
                "rating": "g",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        results = response.json().get("data", [])
    except Exception:
        log.warning("Giphy lookup failed for prompt %r", prompt, exc_info=True)
        return None

    if not results:
        return None

    chosen = random.choice(results)
    url = chosen.get("images", {}).get("original", {}).get("url")
    return url or None
