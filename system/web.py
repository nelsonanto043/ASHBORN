"""Safe web navigation, Google search, and YouTube search helpers for ASHBORN.

Only `http://` and `https://` URLs are allowed — dangerous schemes such as
`file://`, `javascript:`, or `cmd://` are rejected outright.
"""

from __future__ import annotations

import urllib.parse
import webbrowser
from dataclasses import dataclass

KNOWN_SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "gemini": "https://gemini.google.com",
    "aistudio": "https://aistudio.google.com",
    "chatgpt": "https://chatgpt.com",
    "reddit": "https://www.reddit.com",
    "wikipedia": "https://www.wikipedia.org",
    "maps": "https://maps.google.com",
    "spotify": "https://open.spotify.com",
    "netflix": "https://www.netflix.com",
    "linkedin": "https://www.linkedin.com",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "docs": "https://docs.google.com",
    "calendar": "https://calendar.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "discord": "https://discord.com/app",
}


@dataclass(frozen=True)
class WebResult:
    """Outcome of a safe browser action."""

    ok: bool
    message: str
    url: str | None = None


def resolve_safe_url(site_or_url: str) -> str | None:
    """Resolve a known site name or safe HTTP(S) URL. Returns None if unsafe/invalid."""
    raw = site_or_url.strip()
    if not raw:
        return None

    low = raw.lower().rstrip("/")
    if low in KNOWN_SITES:
        return KNOWN_SITES[low]

    # Reject dangerous schemes explicitly.
    if "://" in raw:
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None
        return raw

    # Reject non-http scheme prefixes like `javascript:` or `file:`.
    if ":" in raw.split("/")[0]:
        return None

    # Allow bare domains like "openai.com" or "docs.python.org".
    if "." in raw and " " not in raw:
        candidate = f"https://{raw}"
        parsed = urllib.parse.urlparse(candidate)
        if parsed.netloc and "." in parsed.netloc:
            return candidate

    return None


def open_website(site_or_url: str, *, opener=None) -> WebResult:
    """Open an allow-listed site name or validated HTTP(S) URL in the default browser."""
    url = resolve_safe_url(site_or_url)
    if url is None:
        return WebResult(ok=False, message=f"Blocked or invalid website: '{site_or_url}'.")
    fn = opener or webbrowser.open
    try:
        fn(url)
        return WebResult(ok=True, message=f"Opened {url} in your browser.", url=url)
    except Exception as exc:
        return WebResult(ok=False, message=f"Could not open browser: {exc}", url=url)


def search_web(query: str, *, opener=None) -> WebResult:
    """Open a Google search for `query` in the default browser."""
    cleaned = query.strip()
    if not cleaned:
        return WebResult(ok=False, message="Search query cannot be empty.")
    encoded = urllib.parse.quote_plus(cleaned)
    url = f"https://www.google.com/search?q={encoded}"
    fn = opener or webbrowser.open
    try:
        fn(url)
        return WebResult(ok=True, message=f"Searching Google for '{cleaned}'.", url=url)
    except Exception as exc:
        return WebResult(ok=False, message=f"Could not open search: {exc}", url=url)


def search_youtube(query: str, *, opener=None) -> WebResult:
    """Open a YouTube search for `query` in the default browser."""
    cleaned = query.strip()
    if not cleaned:
        return open_website("youtube", opener=opener)
    encoded = urllib.parse.quote_plus(cleaned)
    url = f"https://www.youtube.com/results?search_query={encoded}"
    fn = opener or webbrowser.open
    try:
        fn(url)
        return WebResult(ok=True, message=f"Searching YouTube for '{cleaned}'.", url=url)
    except Exception as exc:
        return WebResult(ok=False, message=f"Could not open YouTube: {exc}", url=url)
