"""Utility helpers for readme-ai-gen."""

from __future__ import annotations

import base64
import json
import re
import tomllib
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, quote_plus, urlsplit

from .config import (
    ALL_ICONS,
    DEFAULT_THEME,
    ICON_ALIASES,
    LANGUAGE_ICON_MAP,
    PROFILE_SECTIONS_DEFAULT,
    PROJECT_ONLY_SECTIONS,
    PROJECT_SECTIONS_DEFAULT,
    SECTION_ORDER,
    TECH_KEYWORDS,
    THEMES,
)


class ReadmeGenError(Exception):
    """Base exception for the project."""


class URLParseError(ReadmeGenError):
    """Raised when a GitHub URL cannot be parsed."""


class GitHubAPIError(ReadmeGenError):
    """Raised when a GitHub API request fails."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class LLMError(ReadmeGenError):
    """Raised when the LLM call fails."""


class DependencyError(ReadmeGenError):
    """Raised when an optional runtime dependency is unavailable."""


def parse_github_url(url: str) -> tuple[str, str | None, str]:
    """Parse a GitHub profile or repository URL into username, repo, and mode."""
    try:
        parsed = urlsplit(url.strip())
        is_github = parsed.scheme in {"http", "https"} and parsed.netloc.lower() in {"github.com", "www.github.com"}
    except ValueError:
        is_github = False
    if not is_github:
        raise URLParseError("Could not parse GitHub URL. Expected: https://github.com/username")

    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        raise URLParseError("Could not parse GitHub URL. Expected: https://github.com/username")

    # Both names are used in API paths, so accept only the characters GitHub allows.
    username = parts[0]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", username):
        raise URLParseError("That is not a valid GitHub username. Expected: https://github.com/username")
    if len(parts) == 1:
        return username, None, "profile"

    repo = parts[1].removesuffix(".git")
    if repo in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", repo):
        raise URLParseError("For project mode, use: https://github.com/username/repo-name")
    return username, repo, "project"


def normalize_hex_color(color: str | None) -> str:
    """Normalize a theme color or hex string into an uppercase six-character hex value."""
    if not color:
        return THEMES[DEFAULT_THEME]["hex"]
    candidate = color.strip().lower().lstrip("#")
    if candidate in THEMES:
        return THEMES[candidate]["hex"]
    if re.fullmatch(r"[0-9a-fA-F]{6}", candidate):
        return candidate.upper()
    raise ValueError(f"Invalid color value: {color}")


def hex_to_rgb_string(hex_color: str) -> str:
    """Convert a hex color into an RGB string."""
    normalized = normalize_hex_color(hex_color)
    channels = [str(int(normalized[index:index + 2], 16)) for index in range(0, 6, 2)]
    return ",".join(channels)


def resolve_theme(color: str | None) -> dict[str, str]:
    """Resolve a named theme or custom hex value into a full theme dictionary."""
    if not color:
        theme = THEMES[DEFAULT_THEME].copy()
        theme["name"] = DEFAULT_THEME
        return theme

    candidate = color.strip().lower().lstrip("#")
    if candidate in THEMES:
        theme = THEMES[candidate].copy()
        theme["name"] = candidate
        return theme

    normalized = normalize_hex_color(candidate)
    return {
        "name": "custom",
        "hex": normalized,
        "rgb": hex_to_rgb_string(normalized),
        "gradient": THEMES[DEFAULT_THEME]["gradient"],
    }


def encode_capsule_text(text: str) -> str:
    """Encode text for capsule-render URLs."""
    return quote(text, safe="")


def encode_typing_font(font: str) -> str:
    """Encode a font name for the typing SVG service."""
    return quote_plus(font.replace("+", " "))


def encode_typing_line(text: str) -> str:
    """Encode a line for the typing SVG service, which uses semicolons as line separators."""
    return quote_plus(text.replace(";", ","))


def encode_badge_fragment(text: str) -> str:
    """Encode a badge label or value for shields.io."""
    encoded = text.replace("_", "__").replace("-", "--")
    encoded = encoded.replace(" ", "_")
    return quote(encoded, safe="_")


def dedupe_preserve_order(items: Iterable[str]) -> list[str]:
    """Return a list with duplicates removed while preserving order."""
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        output.append(item)
    return output


def years_since(date_string: str | None) -> int:
    """Return the number of full years since the provided ISO timestamp."""
    if not date_string:
        return 0
    created = datetime.fromisoformat(date_string.replace("Z", "+00:00"))
    now = datetime.now(UTC)
    return max(now.year - created.year - ((now.month, now.day) < (created.month, created.day)), 0)


def slugify_identifier(value: str) -> str:
    """Convert arbitrary text into a JavaScript-safe identifier."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", " ", value).strip().split()
    if not cleaned:
        return "profile"
    head, *tail = cleaned
    return head.lower() + "".join(token.title() for token in tail)


def ensure_url_scheme(value: str) -> str:
    """Ensure a URL string includes an HTTP scheme."""
    if value.lower().startswith(("http://", "https://", "mailto:")):
        return value
    return f"https://{value}"


def markdown_link_target(value: str) -> str:
    """Return a URL that cannot break out of a Markdown link or an HTML attribute."""
    return quote(ensure_url_scheme(value.strip()), safe=":/?#@!$&*+,;=%~")


def parse_bio(bio: str | None) -> dict[str, Any]:
    """Parse common profile signals out of a GitHub bio."""
    text = (bio or "").strip()
    lowered = text.lower()
    roles = [
        role.title()
        for role in [
            "developer",
            "engineer",
            "founder",
            "student",
            "researcher",
            "maintainer",
            "designer",
            "consultant",
            "architect",
            "creator",
            "hacker",
        ]
        if re.search(rf"\b{role}s?\b", lowered)
    ]
    stack_keywords = [
        label
        for pattern, label in TECH_KEYWORDS.items()
        if re.search(rf"(?<![\w-])(?:{pattern})(?![\w-])", text, re.IGNORECASE)
    ]

    education_match = re.search(
        r"\b((?:(?i:student|studying|alumn(?:us|a|i)|b\.?tech|m\.?tech|ph\.?d|b\.?sc|m\.?sc)|BS|MS)\b[^|,.;]*)",
        text,
    )
    education = {"summary": education_match.group(1).strip()} if education_match else None

    ventures = dedupe_preserve_order(re.findall(r"(?<![\w.])@([A-Za-z0-9_-]+)", text))

    ask_me_about: list[str] = []
    ask_match = re.search(r"ask me about[:\s]+(.+?)(?:[.!]|$)", text, re.IGNORECASE)
    if ask_match:
        ask_me_about = [
            item.strip().title()
            for item in re.split(r",|/| and |\|", ask_match.group(1))
            if item.strip()
        ]

    fun_fact = None
    for segment in re.split(r"[.!?]", text):
        candidate = segment.strip()
        if re.search(r"\b(?:coffee|music|build\w*|learn\w*|open source|ship(?:s|ping)?)\b", candidate, re.IGNORECASE):
            fun_fact = candidate
            break

    return {
        "roles": dedupe_preserve_order(roles),
        "stack_keywords": dedupe_preserve_order(stack_keywords),
        "education": education,
        "ventures": ventures,
        "fun_fact": fun_fact,
        "ask_me_about": dedupe_preserve_order(ask_me_about),
    }


def extract_social_links(profile: Mapping[str, Any]) -> dict[str, str]:
    """Extract social links from GitHub profile fields and bio text."""
    links: dict[str, str] = {}
    blog = str(profile.get("blog") or "").strip()
    bio = str(profile.get("bio") or "")
    email = str(profile.get("email") or "").strip()
    if blog:
        parsed = urlsplit(ensure_url_scheme(blog))
        portfolio = parsed.netloc + parsed.path if parsed.netloc else blog
        links["portfolio"] = portfolio.strip("/")
    twitter_username = str(profile.get("twitter_username") or "").strip()
    if twitter_username:
        links["twitter"] = f"https://x.com/{twitter_username.lstrip('@')}"
    if email:
        links["email"] = f"mailto:{email}"

    patterns = {
        "linkedin": r"(https?://(?:www\.)?linkedin\.com/[^\s)]+)",
        "youtube": r"(https?://(?:www\.)?youtube\.com/[^\s)]+)",
        "discord": r"(https?://discord\.gg/[^\s)]+)",
        "instagram": r"(https?://(?:www\.)?instagram\.com/[^\s)]+)",
        "pypi": r"(https?://(?:www\.)?pypi\.org/[^\s)]+)",
        "npm": r"(https?://(?:www\.)?npmjs\.com/[^\s)]+)",
        "orcid": r"(https?://(?:www\.)?orcid\.org/[^\s)]+)",
        "telegram": r"(https?://t\.me/[^\s)]+)",
    }
    haystack = " ".join(filter(None, [bio, blog]))
    for platform, pattern in patterns.items():
        match = re.search(pattern, haystack, re.IGNORECASE)
        if match:
            links[platform] = match.group(1)
    return links


def infer_language_proficiency(repo_presence_percent: float) -> str:
    """Convert a language presence percentage into a proficiency label."""
    if repo_presence_percent > 40:
        return "Expert"
    if 20 <= repo_presence_percent <= 40:
        return "Advanced"
    if 5 <= repo_presence_percent < 20:
        return "Intermediate"
    return "Learning"


def parse_csv_list(value: str | None) -> list[str]:
    """Split a comma-separated string into a cleaned list."""
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def count_lines(text: str) -> int:
    """Return the number of lines in a string."""
    return len(text.splitlines())


def strip_markdown_fences(text: str) -> str:
    """Remove wrapping Markdown code fences from model output."""
    stripped = text.strip()
    if re.match(r"```(?:md|markdown)?\s*\n", stripped) and stripped.endswith("```"):
        lines = stripped.splitlines()
        return "\n".join(lines[1:-1]).strip()
    return stripped


def decode_github_content(payload: Mapping[str, Any]) -> str:
    """Decode GitHub contents API payloads into plain text."""
    content = str(payload.get("content") or "")
    if payload.get("encoding") == "base64":
        return base64.b64decode(content).decode("utf-8", errors="replace")
    return content


def extract_env_vars(text: str) -> list[str]:
    """Extract environment variable names from a .env.example file."""
    return dedupe_preserve_order(re.findall(r"^([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))


def parse_requirements(text: str) -> list[str]:
    """Parse a requirements.txt style dependency list."""
    dependencies: list[str] = []
    for line in text.splitlines():
        name = dependency_name(line)
        if name:
            dependencies.append(name)
    return dependencies


def dependency_name(requirement: str) -> str | None:
    """Return the package name of a Python requirement, or None for options, paths and URLs."""
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    if not match or re.match(r"\s*[A-Za-z0-9+.-]+://", requirement):
        return None
    return match.group(1)


def pyproject_dependencies(pyproject: Mapping[str, Any]) -> list[str]:
    """Return dependency names from PEP 621 or Poetry metadata."""
    declared = as_table(pyproject, "project").get("dependencies")
    names = [dependency_name(str(item)) for item in declared] if isinstance(declared, list) else []
    poetry = as_table(as_table(pyproject, "tool"), "poetry")
    names.extend(name for name in as_table(poetry, "dependencies") if name.lower() != "python")
    return [name for name in names if name]


def pyproject_scripts(pyproject: Mapping[str, Any]) -> list[str]:
    """Return console script names from PEP 621 or Poetry metadata."""
    poetry = as_table(as_table(pyproject, "tool"), "poetry")
    return [*as_table(as_table(pyproject, "project"), "scripts"), *as_table(poetry, "scripts")]


def as_table(data: Any, key: str) -> dict[str, Any]:
    """Return a nested table, or an empty dict when it is missing or malformed."""
    value = data.get(key) if isinstance(data, Mapping) else None
    return value if isinstance(value, dict) else {}


def parse_setup_console_scripts(text: str) -> list[str]:
    """Extract console script entry points from setup.py text."""
    match = re.search(r"console_scripts\s*=\s*\[(.*?)\]", text, re.DOTALL)
    if not match:
        return []
    return re.findall(r"['\"]([^'\"]+)['\"]", match.group(1))


def parse_make_targets(text: str) -> list[str]:
    """Extract named Makefile targets."""
    return dedupe_preserve_order(re.findall(r"^([A-Za-z0-9_.-]+):", text, re.MULTILINE))


def parse_package_json(text: str) -> dict[str, Any]:
    """Parse package.json text, returning an empty dict when it is not a valid object."""
    try:
        parsed = json.loads(text.removeprefix("\ufeff"))
    except (ValueError, RecursionError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_pyproject_text(text: str) -> dict[str, Any]:
    """Parse pyproject.toml text, returning an empty dict when it is invalid."""
    return _parse_toml(text)


def parse_cargo_toml(text: str) -> dict[str, Any]:
    """Parse Cargo.toml text, returning an empty dict when it is invalid."""
    return _parse_toml(text)


def _parse_toml(text: str) -> dict[str, Any]:
    """Parse TOML from a third-party repository without trusting it to be valid."""
    try:
        return tomllib.loads(text.removeprefix("\ufeff"))
    except (tomllib.TOMLDecodeError, RecursionError):
        return {}


def parse_go_mod(text: str) -> dict[str, str | None]:
    """Extract module metadata from go.mod text."""
    module_match = re.search(r"^module\s+(.+)$", text, re.MULTILINE)
    version_match = re.search(r"^go\s+(.+)$", text, re.MULTILINE)
    return {
        "module": module_match.group(1).strip() if module_match else None,
        "go_version": version_match.group(1).strip() if version_match else None,
    }


def detect_project_type(project_data: Mapping[str, Any]) -> str:
    """Infer a high-level project type from parsed repository metadata."""
    package_json = project_data.get("package_json") or {}
    scripts = as_table(package_json, "scripts")
    files = {path.lower() for path in project_data.get("files") or []}
    dependencies = {
        dependency.lower()
        for dependency in [
            *as_table(package_json, "dependencies"),
            *as_table(package_json, "devDependencies"),
            *(project_data.get("requirements") or []),
            *pyproject_dependencies(project_data.get("pyproject") or {}),
        ]
    }

    if project_data.get("entry_points") or package_json.get("bin"):
        return "CLI Tool"
    if dependencies & {"flutter", "react-native", "expo"} or files & {"pubspec.yaml", "android", "ios"}:
        return "Mobile App"
    if dependencies & {"react", "next", "nextjs", "vue", "angular", "@angular/core", "svelte"} and (
        scripts.get("start") or scripts.get("dev")
    ):
        return "Web App"
    if dependencies & {"fastapi", "flask", "django", "express"}:
        return "API Server"
    if dependencies & {"pandas", "numpy", "scikit-learn", "sklearn", "torch", "tensorflow", "jupyter"}:
        return "Data Science"
    if "index.html" in files:
        return "Web App"
    if files & {"src/main.rs", "main.go", "main.py", "app.py"}:
        return "Application"
    return "Library/SDK"


def detect_package_manager(project_data: Mapping[str, Any]) -> str | None:
    """Infer the package manager from lockfiles and manifests."""
    files = set(project_data.get("files") or [])
    pyproject = project_data.get("pyproject") or {}
    if project_data.get("package_json"):
        lockfiles = {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun"}
        return next((manager for lockfile, manager in lockfiles.items() if lockfile in files), "npm")
    if pyproject or project_data.get("requirements") or project_data.get("setup_py"):
        if "uv.lock" in files:
            return "uv"
        return "poetry" if as_table(as_table(pyproject, "tool"), "poetry") else "pip"
    if project_data.get("cargo"):
        return "cargo"
    if project_data.get("go_mod"):
        return "go"
    if "pubspec.yaml" in files:
        return "flutter"
    return None


def infer_install_command(project_data: Mapping[str, Any]) -> str:
    """Infer the command that installs dependencies in a fresh clone, or an empty string.

    The commands work from the checkout: whether a package is published to a registry
    cannot be told from the repository alone.
    """
    manager = detect_package_manager(project_data)
    if manager == "pip":
        if as_table(project_data.get("pyproject"), "project") or project_data.get("setup_py"):
            return "pip install -e ."
        return "pip install -r requirements.txt" if project_data.get("requirements") else ""
    return {
        "npm": "npm install",
        "pnpm": "pnpm install",
        "yarn": "yarn install",
        "bun": "bun install",
        "uv": "uv sync",
        "poetry": "poetry install",
        "cargo": "cargo build --release",
        "go": "go build ./...",
        "flutter": "flutter pub get",
    }.get(manager or "", "")


def infer_run_command(project_data: Mapping[str, Any]) -> str:
    """Infer a run command from parsed repository metadata, or an empty string."""
    package_json = project_data.get("package_json") or {}
    scripts = as_table(package_json, "scripts")
    files = set(project_data.get("files") or [])
    manager = detect_package_manager(project_data)

    if package_json:
        for script in ("dev", "start"):
            if scripts.get(script):
                return f"{manager} run {script}"
        if package_json.get("bin"):
            return "npx ."
    if manager in {"pip", "uv", "poetry"}:
        prefix = "" if manager == "pip" else f"{manager} run "
        entry_points = [entry.split("=")[0].strip() for entry in project_data.get("entry_points") or []]
        if entry_points and re.fullmatch(r"[A-Za-z0-9._-]+", entry_points[0]):
            return prefix + entry_points[0]
        if "manage.py" in files:
            return f"{prefix}python manage.py runserver"
        for script in ("main.py", "app.py"):
            if script in files:
                return f"{prefix}python {script}"
    if manager == "cargo" and ("src/main.rs" in files or (project_data.get("cargo") or {}).get("bin")):
        return "cargo run"
    if manager == "go" and "main.go" in files:
        return "go run ."
    if manager == "flutter":
        return "flutter run"
    if "run" in (project_data.get("make_targets") or []):
        return "make run"
    if files & {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}:
        return "docker compose up"
    return ""


def resolve_icon(name: str) -> str:
    """Map a technology name to its skillicons.dev name, leaving unknown names normalized."""
    token = re.sub(r"[^a-z0-9+#]", "", name.lower())
    return ICON_ALIASES.get(token, token)


def main_languages(context: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the ten most used languages, without traces below one percent in a project."""
    minimum = 1 if context.get("mode") == "project" else 0
    languages = sorted((context.get("languages") or {}).items(), key=lambda item: item[1]["percent"], reverse=True)
    return {name: data for name, data in languages[:10] if data["percent"] >= minimum}


def detect_icons_from_context(context: Mapping[str, Any]) -> list[str]:
    """Infer a reasonable default icon set from fetched profile and project data."""
    icons = [LANGUAGE_ICON_MAP.get(language, "") for language in main_languages(context)]
    icons.extend(resolve_icon(str(item)) for item in (context.get("project") or {}).get("stack") or [])
    if context.get("mode") != "project":
        icons.extend(resolve_icon(keyword) for keyword in (context.get("bio_parsed") or {}).get("stack_keywords") or [])
    icons.extend(["git", "github"])
    return dedupe_preserve_order([icon for icon in icons if icon in ALL_ICONS])[:12]


def get_default_sections(mode: str) -> list[str]:
    """Return the default section list for a generation mode."""
    if mode == "project":
        return PROJECT_SECTIONS_DEFAULT.copy()
    return PROFILE_SECTIONS_DEFAULT.copy()


def order_sections(sections: Iterable[str]) -> list[str]:
    """Sort selected sections into the documented output order."""
    selected = set(sections)
    return [section for section in SECTION_ORDER if section in selected]


def select_sections(requested: Iterable[str], mode: str) -> list[str]:
    """Validate requested section names and return them in output order for a mode."""
    names = list(requested)
    unknown = [name for name in names if name not in SECTION_ORDER]
    if unknown:
        raise ValueError(f"Unknown section: {unknown[0][:40]}. Choose from: {', '.join(SECTION_ORDER)}")
    if mode != "project":
        names = [name for name in names if name not in PROJECT_ONLY_SECTIONS]
    return order_sections({"header", *(names or get_default_sections(mode)), "footer"})


def build_repo_tree(paths: Iterable[str], max_depth: int = 3, max_lines: int = 60) -> str:
    """Render a repository tree, showing fewer levels when the full tree would be too long."""
    skip_parts = {"node_modules", ".git", "__pycache__", "dist", ".next", ".cache", "venv", ".venv"}
    tree: dict[str, Any] = {}

    for raw_path in paths:
        pure = PurePosixPath(raw_path)
        if skip_parts.intersection(pure.parts):
            continue
        node = tree
        for part in pure.parts[:max_depth]:
            node = node.setdefault(part, {})

    comments = {
        "tests": "test suite",
        "test": "test suite",
        "pyproject.toml": "packaging and dependency metadata",
        "package.json": "scripts and dependencies",
        ".github": "automation and workflow files",
    }

    def render(node: dict[str, Any], depth: int, prefix: str = "") -> list[str]:
        lines: list[str] = []
        items = sorted(node.items(), key=lambda item: (bool(item[1]), item[0].lower()))
        for index, (name, child) in enumerate(items):
            connector = "└──" if index == len(items) - 1 else "├──"
            line = f"{prefix}{connector} {name}"
            if name in comments:
                line += f"  # {comments[name]}"
            lines.append(line)
            if child and depth > 1:
                extension = "    " if index == len(items) - 1 else "│   "
                lines.extend(render(child, depth - 1, prefix + extension))
        return lines

    for depth in range(max_depth, 0, -1):
        lines = render(tree, depth)
        if len(lines) <= max_lines:
            return "\n".join(lines)
    # Even the top level is too long. Directories say more about a project than loose files.
    names = sorted(tree, key=lambda name: (not tree[name], name.startswith("."), name.lower()))
    return "\n".join([*(f"├── {name}" for name in names[: max_lines - 1]), "└── ..."])


def safe_excerpt(text: str | None, limit: int = 1200) -> str:
    """Return a trimmed excerpt for prompt context."""
    if not text:
        return ""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."
