"""Safe Social Media Studio helpers and official API publishers for ASHBORN.

Safety & privacy model:
- No browser scraping, no fake/headless logins, no password storage in SQLite.
- Official API credentials are read exclusively from environment variables / `.env`
  and never logged, printed, or stored in the database.
- AI tool-calling may only create DRAFTS — live publishing always requires the
  user to review the post and click Confirm inside the UI.
"""

from __future__ import annotations

import logging
import os
import webbrowser
from dataclasses import dataclass
from typing import Any

import requests

logger = logging.getLogger("ashborn.social")


@dataclass(frozen=True)
class PlatformSpec:
    """Formatting rules and composer URL for a supported social platform."""

    platform_id: str
    display_name: str
    char_limit: int
    composer_url: str
    supports_direct_api: bool
    api_note: str


PLATFORM_SPECS: dict[str, PlatformSpec] = {
    "linkedin": PlatformSpec(
        platform_id="linkedin",
        display_name="LinkedIn",
        char_limit=3000,
        composer_url="https://www.linkedin.com/feed/",
        supports_direct_api=True,
        api_note="Uses LINKEDIN_ACCESS_TOKEN + LINKEDIN_AUTHOR_URN in .env",
    ),
    "x": PlatformSpec(
        platform_id="x",
        display_name="X / Twitter",
        char_limit=280,
        composer_url="https://x.com/compose/post",
        supports_direct_api=True,
        api_note="Uses X_ACCESS_TOKEN (OAuth2 user token) in .env",
    ),
    "instagram": PlatformSpec(
        platform_id="instagram",
        display_name="Instagram",
        char_limit=2200,
        composer_url="https://www.instagram.com/",
        supports_direct_api=True,
        api_note="Uses IG_USER_ID + IG_ACCESS_TOKEN + public image URL in .env",
    ),
    "youtube": PlatformSpec(
        platform_id="youtube",
        display_name="YouTube",
        char_limit=5000,
        composer_url="https://studio.youtube.com/",
        supports_direct_api=False,
        api_note="Video upload uses YouTube Studio (drafts titles, descriptions & tags)",
    ),
}

TONE_OPTIONS: tuple[str, ...] = (
    "Professional",
    "Witty (JARVIS)",
    "Casual",
    "Educational",
    "Promotional",
)


@dataclass(frozen=True)
class PublishResult:
    """Outcome of an official API publish attempt."""

    ok: bool
    platform: str
    message: str
    published_url: str = ""


def _redact(text: str, secret: str) -> str:
    if secret and len(secret) >= 6:
        return text.replace(secret, "[REDACTED]")
    return text


def get_platform_spec(platform: str) -> PlatformSpec:
    key = platform.strip().lower()
    return PLATFORM_SPECS.get(key, PLATFORM_SPECS["linkedin"])


def format_caption(content: str, hashtags: str = "") -> str:
    """Join caption body and normalized hashtags cleanly."""
    body = content.strip()
    tags_raw = hashtags.strip()
    if not tags_raw:
        return body
    normalized_tags: list[str] = []
    for token in tags_raw.replace(",", " ").split():
        clean = token.strip()
        if not clean:
            continue
        if not clean.startswith("#"):
            clean = f"#{clean}"
        if clean not in normalized_tags:
            normalized_tags.append(clean)
    if not normalized_tags:
        return body
    return f"{body}\n\n{' '.join(normalized_tags)}" if body else " ".join(normalized_tags)


def open_platform_composer(platform: str, *, opener=None) -> tuple[bool, str]:
    spec = get_platform_spec(platform)
    fn = opener or webbrowser.open
    try:
        fn(spec.composer_url)
        return (True, f"Opened {spec.display_name} in your browser.")
    except Exception as exc:
        return (False, f"Could not open {spec.display_name}: {exc}")


def build_social_draft_prompt(platform: str, topic: str, tone: str = "Professional") -> str:
    """Construct a concise prompt asking Gemini for a ready-to-post caption + hashtags."""
    spec = get_platform_spec(platform)
    return (
        f"Write ONE ready-to-publish {spec.display_name} post about: {topic.strip()}\n"
        f"Tone: {tone}\n"
        f"Keep the total caption plus hashtags strictly under {spec.char_limit} characters.\n"
        "Respond in EXACTLY this plain format (no markdown fences):\n"
        "TITLE: <short 3-6 word internal title>\n"
        "CONTENT: <the post caption>\n"
        "HASHTAGS: <3 to 6 relevant space-separated hashtags>\n"
    )


def parse_ai_draft_response(raw_text: str, fallback_title: str = "New Draft") -> dict[str, str]:
    """Parse TITLE / CONTENT / HASHTAGS lines safely from Gemini output."""
    text = raw_text.strip()
    title = fallback_title.strip() or "New Draft"
    hashtags = ""
    content_lines: list[str] = []
    mode = "content"

    for line in text.splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        if upper.startswith("TITLE:"):
            val = stripped[6:].strip()
            if val:
                title = val[:80]
            mode = "title"
        elif upper.startswith("HASHTAGS:"):
            hashtags = stripped[9:].strip()
            mode = "hashtags"
        elif upper.startswith("CONTENT:"):
            val = stripped[8:].strip()
            if val:
                content_lines.append(val)
            mode = "content"
        else:
            if mode == "content":
                content_lines.append(line)
            elif mode == "hashtags" and stripped.startswith("#"):
                hashtags = f"{hashtags} {stripped}".strip()

    content = "\n".join(content_lines).strip() or text
    return {"title": title, "content": content, "hashtags": hashtags}


def platform_api_status() -> dict[str, bool]:
    """Return non-sensitive boolean status showing which official APIs are configured."""
    return {
        "x": bool((os.environ.get("X_ACCESS_TOKEN") or "").strip()),
        "linkedin": bool(
            (os.environ.get("LINKEDIN_ACCESS_TOKEN") or "").strip()
            and (os.environ.get("LINKEDIN_AUTHOR_URN") or "").strip()
        ),
        "instagram": bool(
            (os.environ.get("IG_USER_ID") or "").strip()
            and (os.environ.get("IG_ACCESS_TOKEN") or "").strip()
        ),
        "youtube": False,
    }


def publish_post_via_api(
    platform: str,
    caption: str,
    *,
    image_url: str = "",
    http_post: Any | None = None,
) -> PublishResult:
    """Publish an explicitly user-confirmed post via official platform REST APIs."""
    spec = get_platform_spec(platform)
    text = caption.strip()
    if not text:
        return PublishResult(ok=False, platform=spec.platform_id, message="Post caption cannot be empty.")
    if len(text) > spec.char_limit:
        return PublishResult(
            ok=False,
            platform=spec.platform_id,
            message=f"Caption is {len(text)} chars, exceeding {spec.display_name}'s {spec.char_limit}-char limit.",
        )

    post_fn = http_post or requests.post

    if spec.platform_id == "x":
        token = (os.environ.get("X_ACCESS_TOKEN") or "").strip()
        if not token:
            return PublishResult(
                ok=False,
                platform="x",
                message="X API not configured. Add X_ACCESS_TOKEN to .env, or use Copy & Open X.",
            )
        try:
            resp = post_fn(
                "https://api.x.com/2/tweets",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"text": text},
                timeout=15,
            )
            if 200 <= resp.status_code < 300:
                data = resp.json().get("data", {})
                tid = str(data.get("id", ""))
                url = f"https://x.com/i/web/status/{tid}" if tid else ""
                return PublishResult(ok=True, platform="x", message="Published to X successfully.", published_url=url)
            return PublishResult(
                ok=False,
                platform="x",
                message=_redact(f"X API rejected post (HTTP {resp.status_code}): {resp.text[:200]}", token),
            )
        except Exception as exc:
            return PublishResult(ok=False, platform="x", message=_redact(f"X publish failed: {exc}", token))

    if spec.platform_id == "linkedin":
        token = (os.environ.get("LINKEDIN_ACCESS_TOKEN") or "").strip()
        author = (os.environ.get("LINKEDIN_AUTHOR_URN") or "").strip()
        if not token or not author:
            return PublishResult(
                ok=False,
                platform="linkedin",
                message=(
                    "LinkedIn API not configured. Add LINKEDIN_ACCESS_TOKEN and LINKEDIN_AUTHOR_URN to .env, "
                    "or use Copy & Open LinkedIn."
                ),
            )
        payload = {
            "author": author,
            "lifecycleState": "PUBLISHED",
            "specificContent": {
                "com.linkedin.ugc.ShareContent": {
                    "shareCommentary": {"text": text},
                    "shareMediaCategory": "NONE",
                }
            },
            "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
        }
        try:
            resp = post_fn(
                "https://api.linkedin.com/v2/ugcPosts",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "X-Restli-Protocol-Version": "2.0.0",
                },
                json=payload,
                timeout=15,
            )
            if 200 <= resp.status_code < 300:
                return PublishResult(
                    ok=True,
                    platform="linkedin",
                    message="Published to LinkedIn successfully.",
                    published_url="https://www.linkedin.com/feed/",
                )
            return PublishResult(
                ok=False,
                platform="linkedin",
                message=_redact(f"LinkedIn API rejected post (HTTP {resp.status_code}): {resp.text[:200]}", token),
            )
        except Exception as exc:
            return PublishResult(ok=False, platform="linkedin", message=_redact(f"LinkedIn publish failed: {exc}", token))

    if spec.platform_id == "instagram":
        ig_user = (os.environ.get("IG_USER_ID") or "").strip()
        token = (os.environ.get("IG_ACCESS_TOKEN") or "").strip()
        if not ig_user or not token:
            return PublishResult(
                ok=False,
                platform="instagram",
                message=(
                    "Instagram Graph API not configured. Add IG_USER_ID and IG_ACCESS_TOKEN to .env, "
                    "or use Copy & Open Instagram."
                ),
            )
        if not image_url.strip().startswith("https://"):
            return PublishResult(
                ok=False,
                platform="instagram",
                message=(
                    "Instagram Graph API requires a public HTTPS image URL. "
                    "Use Copy & Open Instagram to upload directly from your laptop."
                ),
            )
        try:
            create = post_fn(
                f"https://graph.facebook.com/v21.0/{ig_user}/media",
                data={"image_url": image_url.strip(), "caption": text, "access_token": token},
                timeout=15,
            )
            if create.status_code >= 300:
                return PublishResult(
                    ok=False,
                    platform="instagram",
                    message=_redact(f"Instagram media creation failed (HTTP {create.status_code}).", token),
                )
            creation_id = create.json().get("id", "")
            pub = post_fn(
                f"https://graph.facebook.com/v21.0/{ig_user}/media_publish",
                data={"creation_id": creation_id, "access_token": token},
                timeout=15,
            )
            if 200 <= pub.status_code < 300:
                return PublishResult(
                    ok=True,
                    platform="instagram",
                    message="Published to Instagram successfully.",
                    published_url="https://www.instagram.com/",
                )
            return PublishResult(
                ok=False,
                platform="instagram",
                message=_redact(f"Instagram publish failed (HTTP {pub.status_code}).", token),
            )
        except Exception as exc:
            return PublishResult(ok=False, platform="instagram", message=_redact(f"Instagram publish failed: {exc}", token))

    return PublishResult(
        ok=False,
        platform=spec.platform_id,
        message=f"Direct API publishing is not used for {spec.display_name}. Use Copy & Open {spec.display_name}.",
    )
