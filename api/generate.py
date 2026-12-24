"""Vercel serverless endpoint for web-based README generation."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from http.server import BaseHTTPRequestHandler
from typing import Any

from dotenv import load_dotenv

from readme_ai_gen.config import (
    ANIMATIONS,
    BADGE_STYLES,
    DEFAULT_ANIMATION,
    DEFAULT_BADGE_STYLE,
    DEFAULT_FONT,
    DEFAULT_HEADER,
    DEFAULT_HEIGHT,
    DEFAULT_LLM,
    DEFAULT_OUTPUT_LENGTH,
    DEFAULT_STATS_THEME,
    DEFAULT_TONE,
    FONTS,
    HEADER_TYPES,
    OUTPUT_LENGTHS,
    PROVIDERS,
    STATS_THEMES,
    TONES,
)
from readme_ai_gen.fallback import render_fallback_readme
from readme_ai_gen.renderer import ReadmeRenderer
from readme_ai_gen.utils import (
    GitHubAPIError,
    LLMError,
    URLParseError,
    parse_csv_list,
    parse_github_url,
    resolve_icon,
    resolve_theme,
    select_sections,
)

load_dotenv()
logger = logging.getLogger("readme_ai_gen.api")

MAX_BODY_BYTES = 16 * 1024
MAX_ICONS = 30
MIN_HEIGHT, MAX_HEIGHT = 120, 320
# vercel.json allows 60 seconds. Leave room to answer before the platform cuts the request off.
FETCH_BUDGET = 25.0
TOTAL_BUDGET = 52.0


class RequestError(Exception):
    """A request that is rejected before any work is done."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def build_web_config(payload: Any) -> dict[str, Any]:
    """Validate a request payload and build the shared runtime config."""
    if not isinstance(payload, dict):
        raise RequestError("Request body must be a JSON object.")
    url = _text(payload, "url")
    if not url:
        raise RequestError("GitHub URL is required.")

    try:
        _, repo, detected_mode = parse_github_url(url)
        mode = _choice(payload, "mode", ("auto", "profile", "project"), "auto")
        if mode == "project" and not repo:
            raise RequestError("For project mode, use: https://github.com/username/repo-name")
        if mode == "profile" and repo:
            raise RequestError("For profile mode, use: https://github.com/username")
        theme = resolve_theme(_text(payload, "color"))
        sections = select_sections(_text_list(payload, "sections"), detected_mode)
    except (URLParseError, ValueError) as exc:
        raise RequestError(str(exc)) from exc

    icons = [icon for icon in map(resolve_icon, _text_list(payload, "icons")) if icon]
    return {
        "url": url,
        "mode": detected_mode,
        "theme": theme["name"],
        "color": theme["hex"],
        "gradient": theme["gradient"],
        "header_type": _choice(payload, "header_type", HEADER_TYPES, DEFAULT_HEADER),
        "animation": _choice(payload, "animation", ANIMATIONS, DEFAULT_ANIMATION),
        "font": _choice(payload, "font", FONTS, DEFAULT_FONT),
        "stats_theme": _choice(payload, "stats_theme", STATS_THEMES, DEFAULT_STATS_THEME),
        "badge_style": _choice(payload, "badge_style", BADGE_STYLES, DEFAULT_BADGE_STYLE),
        "height": _height(payload),
        "sections": sections,
        "icons": icons[:MAX_ICONS],
        "llm": _choice(payload, "llm", PROVIDERS, os.getenv("DEFAULT_LLM") or DEFAULT_LLM),
        "gemini_model": os.getenv("GEMINI_MODEL") or None,
        "groq_model": os.getenv("GROQ_MODEL") or None,
        "nvidia_model": os.getenv("NVIDIA_MODEL") or None,
        "openai_model": os.getenv("OPENAI_MODEL") or None,
        "output_length": _choice(payload, "output_length", tuple(OUTPUT_LENGTHS.values()), DEFAULT_OUTPUT_LENGTH),
        "tone": _choice(payload, "tone", tuple(TONES.values()), DEFAULT_TONE),
        "enable_thinking": False,  # too slow for a serverless request
    }


def _text(payload: dict[str, Any], key: str) -> str:
    """Return a trimmed string field, or an empty string when it is absent."""
    value = payload.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise RequestError(f"{key} must be a string.")
    return value.strip()


def _text_list(payload: dict[str, Any], key: str) -> list[str]:
    """Return a list field sent either as a JSON array or as comma-separated text."""
    value = payload.get(key)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return [item.strip() for item in value if item.strip()]
    return parse_csv_list(_text(payload, key))


def _choice(payload: dict[str, Any], key: str, allowed: tuple[str, ...] | list[str], default: str) -> str:
    """Return a field restricted to known values. They end up in URLs and in the prompt."""
    value = _text(payload, key) or default
    if value not in allowed:
        raise RequestError(f"Invalid {key}. Use one of: {', '.join(allowed)}")
    return value


def _height(payload: dict[str, Any]) -> int:
    """Return the capsule height within the range offered by the form."""
    try:
        height = int(payload.get("height") or DEFAULT_HEIGHT)
    except (TypeError, ValueError, OverflowError):
        height = 0
    if not MIN_HEIGHT <= height <= MAX_HEIGHT:
        raise RequestError(f"height must be a number between {MIN_HEIGHT} and {MAX_HEIGHT}.")
    return height


async def generate_readme(config: dict[str, Any]) -> dict[str, Any]:
    """Generate a README and describe where its text came from.

    When the provider has no key or fails, the README is built from the template instead and
    the response says so.
    """
    started = time.monotonic()
    renderer = ReadmeRenderer()
    try:
        prepared = await asyncio.wait_for(
            # Visitors must not reach repositories that only the server's token can see.
            renderer.prepare(config["url"], config, github_token=os.getenv("GITHUB_TOKEN"), allow_private=False),
            timeout=FETCH_BUDGET,
        )
    except TimeoutError as exc:
        raise RequestError("GitHub took too long to answer. Try again.", 504) from exc

    provider = config["llm"]
    markdown = notice = None
    if renderer.generator.has_key(provider):
        remaining = TOTAL_BUDGET - (time.monotonic() - started)
        prepared.config["llm_timeout"] = remaining
        try:
            markdown = await asyncio.wait_for(renderer.generate(prepared, provider), timeout=remaining)
        except (LLMError, TimeoutError) as exc:
            logger.warning("%s generation failed: %s", provider, exc)
            notice = f"The {provider} request failed, so this README was built from the template without AI."
    else:
        notice = f"No API key is configured for {provider}, so this README was built from the template without AI."
    if markdown is None:
        markdown = render_fallback_readme(prepared.context, prepared.config, prepared.built_urls)

    context = prepared.context
    return {
        "ok": True,
        "markdown": markdown,
        "source": "template" if notice else "llm",
        "notice": notice,
        "lineCount": len(markdown.splitlines()),
        "mode": context["mode"],
        "username": context["username"],
        "repo": context.get("repo"),
        "displayName": context["display_name"],
        "summary": {
            "repos": context["public_repos"],
            "followers": context["followers"],
            "stars": context["total_stars"],
            "languages": list(context.get("languages", {}).keys())[:4],
        },
    }


def describe_github_error(exc: GitHubAPIError) -> tuple[int, str]:
    """Translate a GitHub failure into a status and a message meant for web visitors."""
    if exc.status_code == 404:
        return 404, "GitHub user or public repository not found. Check the URL."
    if exc.status_code == 429:
        return 429, "GitHub's API rate limit is used up for now. Try again later."
    return 502, "GitHub could not be reached or returned an error. Try again."


class handler(BaseHTTPRequestHandler):
    """Serve README generation requests for the frontend."""

    def do_OPTIONS(self) -> None:  # noqa: N802
        """List the supported methods. Other origins get no CORS headers on purpose."""
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        """Expose a small health payload for the web client."""
        self._write_json(
            200,
            {
                "ok": True,
                "service": "readme-ai-gen",
                "providers": {name: bool(os.getenv(f"{name.upper()}_API_KEY")) for name in PROVIDERS},
            },
        )

    def do_POST(self) -> None:  # noqa: N802
        """Generate a README from the posted JSON payload."""
        try:
            config = build_web_config(self._read_json())
            self._write_json(200, asyncio.run(generate_readme(config)))
        except RequestError as exc:
            self._write_json(exc.status_code, {"ok": False, "error": str(exc)})
        except GitHubAPIError as exc:
            logger.warning("GitHub request failed: %s", exc)
            status_code, message = describe_github_error(exc)
            self._write_json(status_code, {"ok": False, "error": message})
        except Exception:
            logger.exception("Unhandled error while generating a README")
            self._write_json(500, {"ok": False, "error": "Unexpected server error. Try again."})

    def _read_json(self) -> Any:
        """Read a size-limited JSON body."""
        content_type = self.headers.get("Content-Type") or ""
        if content_type.split(";")[0].strip().lower() != "application/json":
            raise RequestError("Send the request as application/json.", 415)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            raise RequestError("Invalid Content-Length header.")
        if length > MAX_BODY_BYTES:
            raise RequestError("Request body is too large.", 413)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, RecursionError) as exc:
            raise RequestError("Request body must be valid JSON.") from exc

    def _write_json(self, status_code: int, payload: dict[str, Any]) -> None:
        """Write a JSON response."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
