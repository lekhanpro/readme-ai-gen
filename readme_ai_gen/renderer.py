"""Orchestration layer for preparing and generating README output."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .builder import ReadmeBuilder
from .fetcher import GitHubFetcher
from .generator import ReadmeGenerator
from .utils import detect_icons_from_context


@dataclass
class PreparedReadme:
    """Container for fetched context, normalized config, and built URLs."""

    context: dict[str, Any]
    config: dict[str, Any]
    built_urls: dict[str, Any]


class ReadmeRenderer:
    """Prepare context and invoke the configured generator."""

    def __init__(self, generator: ReadmeGenerator | None = None):
        """Store a reusable generator instance."""
        self.generator = generator or ReadmeGenerator()

    async def prepare(
        self,
        url: str,
        config: dict[str, Any],
        github_token: str | None = None,
        status_callback: Callable[[str], None] | None = None,
        allow_private: bool = True,
    ) -> PreparedReadme:
        """Fetch GitHub data and pre-build all third-party asset URLs."""
        fetcher = GitHubFetcher(url, token=github_token, allow_private=allow_private)
        fetcher.status_callback = status_callback
        context = await fetcher.fetch_all()

        normalized_config = dict(config)
        if not normalized_config.get("icons"):
            normalized_config["icons"] = detect_icons_from_context(context)

        built_urls = ReadmeBuilder(context, normalized_config).build_all()
        return PreparedReadme(context=context, config=normalized_config, built_urls=built_urls)

    async def generate(
        self,
        prepared: PreparedReadme,
        provider: str,
        status_callback: Callable[[str], None] | None = None,
    ) -> str:
        """Generate Markdown from a prepared context and built URLs."""
        if status_callback:
            status_callback(f"Calling {provider.title()} API...")
        return await self.generator.generate(prepared.context, prepared.config, prepared.built_urls, provider)

    async def render(
        self,
        url: str,
        config: dict[str, Any],
        provider: str,
        github_token: str | None = None,
        status_callback: Callable[[str], None] | None = None,
    ) -> tuple[PreparedReadme, str]:
        """Prepare context and generate the final README in one call."""
        prepared = await self.prepare(url, config, github_token=github_token, status_callback=status_callback)
        markdown = await self.generate(prepared, provider, status_callback=status_callback)
        return prepared, markdown
