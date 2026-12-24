"""Deterministic README rendering used when no LLM provider is configured."""

from __future__ import annotations

import json
from html import escape
from typing import Any

from .config import SNAKE_SETUP_COMMENT
from .utils import markdown_link_target, slugify_identifier

SECTION_HEADINGS = {
    "about": "# About",
    "ventures": "# Ventures",
    "opensource": "# Open Source",
    "tech": "# Tech Arsenal",
    "stats": "# Stats",
    "contrib_graph": "# Contribution Graph",
    "trophies": "# Trophies",
    "quote": "# Quote",
    "social": "# Socials",
    "features": "# Features",
    "install": "# Installation",
    "usage": "# Usage",
    "tree": "# Project Structure",
    "contribute": "# Contributing",
    "snake": "# Snake",
}


def render_fallback_readme(context: dict[str, Any], config: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render a complete README without calling an LLM."""
    sections = config["sections"]
    output: list[str] = []

    hero = _render_hero(context, config, built_urls)
    if hero:
        output.append(hero)

    for section in sections:
        if section in {"header", "typing", "badges", "footer"}:
            continue
        rendered = _render_section(section, context, config, built_urls)
        if not rendered:
            continue
        output.append("---")
        output.append(rendered)

    output.append("---")
    output.append(_render_footer(context, built_urls))

    return "\n\n".join(part.strip() for part in output if part).strip() + "\n"


def _centered(*lines: str) -> str:
    """Center Markdown content. GitHub only parses Markdown inside HTML after a blank line."""
    return "\n".join(['<div align="center">', "", *lines, "", "</div>"])


def _card_grid(cards: list[str]) -> list[str]:
    """Lay out HTML cards in a two-column table."""
    style = "border:1px solid #30363d;border-radius:6px;padding:10px;background:#161b22"
    cells = [f'<td style="{style}" valign="top" width="50%">{card}</td>' for card in cards]
    rows = ["".join(cells[index : index + 2]) for index in range(0, len(cells), 2)]
    return ["<table>", *(f"  <tr>{row}</tr>" for row in rows), "</table>"]


def _js_object(name: str, fields: dict[str, Any]) -> str:
    """Render a JavaScript object literal, leaving out fields without a value."""
    lines = [f"  {key}: {json.dumps(value, ensure_ascii=False)}," for key, value in fields.items() if value]
    return "\n".join(["```js", f"const {name} = {{", *lines, "};", "```"])


def _render_hero(context: dict[str, Any], config: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the centered header, typing banner, and badges cluster."""
    blocks: list[str] = []
    if "header" in config["sections"]:
        blocks.append(f"![Header]({built_urls['capsule_header_url']})")
    if "typing" in config["sections"]:
        target = markdown_link_target(context.get("blog_url") or f"github.com/{context['username']}")
        blocks.append(f"[![Typing SVG]({built_urls['typing_svg_url']})]({target})")
    if "badges" in config["sections"]:
        is_project = context["mode"] == "project"
        badges = built_urls["project_badges"] if is_project else built_urls["profile_badges"] + built_urls["social_badges"]
        blocks.append("\n".join(badges))
    return _centered("\n\n".join(blocks))


def _render_section(section: str, context: dict[str, Any], config: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Dispatch a single section render."""
    handlers = {
        "snake": _render_snake,
        "about": _render_about,
        "ventures": _render_ventures,
        "opensource": _render_opensource,
        "tech": _render_tech,
        "stats": _render_stats,
        "contrib_graph": _render_contrib_graph,
        "trophies": _render_trophies,
        "quote": _render_quote,
        "social": _render_social,
        "features": _render_features,
        "install": _render_install,
        "usage": _render_usage,
        "tree": _render_tree,
        "contribute": _render_contribute,
    }
    handler = handlers.get(section)
    if not handler:
        return ""
    return handler(context, config, built_urls)


def _render_snake(_: dict[str, Any], __: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the snake section."""
    return "\n\n".join([SECTION_HEADINGS["snake"], _centered(f"![snake]({built_urls['snake_url']})"), SNAKE_SETUP_COMMENT])


def _render_about(context: dict[str, Any], _: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the about table for profile or project mode."""
    if context["mode"] == "project":
        project = context["project"]
        code = _js_object(
            "project",
            {
                "name": project["name"],
                "type": project.get("type"),
                "stack": project.get("stack"),
                "install": project.get("install_command"),
                "license": project.get("license"),
                "author": context["username"],
            },
        )
    else:
        bio = context.get("bio_parsed", {})
        code = _js_object(
            slugify_identifier(context["username"]),
            {
                "location": context.get("location"),
                "education": (bio.get("education") or {}).get("summary"),
                "roles": bio.get("roles"),
                "topics": (context.get("all_topics") or [])[:4],
                "askMeAbout": bio.get("ask_me_about"),
                "funFact": bio.get("fun_fact"),
                "yearsOnGitHub": context.get("years_on_github"),
            },
        )
    # The tags after a blank line stay unindented, otherwise GitHub shows them as a code block.
    return "\n".join(
        [
            SECTION_HEADINGS["about"],
            "",
            "<table>",
            "<tr>",
            "<td style=\"border:none\" valign=\"top\" width=\"58%\">",
            "",
            code,
            "",
            "</td>",
            "<td style=\"border:none\" valign=\"top\" width=\"42%\">",
            f"<img src=\"{escape(built_urls['stats_card_url'])}\" alt=\"Stats card\" />",
            "</td>",
            "</tr>",
            "</table>",
        ]
    )


def _render_ventures(context: dict[str, Any], _: dict[str, Any], __: dict[str, Any]) -> str:
    """Render the organizations found in the bio and on the profile."""
    descriptions = {name: "" for name in context.get("bio_parsed", {}).get("ventures", [])}
    descriptions.update({org["login"]: org.get("description") or "" for org in context.get("orgs", [])})
    cards = [
        f'<a href="https://github.com/{escape(name)}"><strong>{escape(name)}</strong></a>'
        + (f"<br/>{escape(description)}" if description else "")
        for name, description in list(descriptions.items())[:4]
    ]
    if not cards:
        return ""
    return "\n".join([SECTION_HEADINGS["ventures"], "", *_card_grid(cards)])


def _render_opensource(context: dict[str, Any], _: dict[str, Any], __: dict[str, Any]) -> str:
    """Render pinned and top repositories for profile mode."""
    selected: dict[str, dict[str, Any]] = {}
    for repo in [*(context.get("pinned_repos") or []), *(context.get("top_repos") or [])]:
        if repo.get("name"):
            selected.setdefault(repo["name"], repo)
    cards = []
    for name, repo in list(selected.items())[:4]:
        is_owner = str(repo.get("owner") or context["username"]).lower() == context["username"].lower()
        facts = [
            repo.get("language"),
            f"⭐ {repo.get('stars', 0)}",
            f"🍴 {repo.get('forks', 0)}",
            "Owner" if is_owner else "Contributor",
        ]
        lines = [f"<strong>{escape(name)}</strong>", escape(repo.get("description") or "")]
        lines.append(" · ".join(escape(fact) for fact in facts if fact))
        cards.append("<br/>".join(line for line in lines if line))
    if not cards:
        return ""
    return "\n".join([SECTION_HEADINGS["opensource"], "", *_card_grid(cards)])


def _render_tech(context: dict[str, Any], _: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render languages and tools rows."""
    lines = [SECTION_HEADINGS["tech"], ""]
    if built_urls.get("language_badges"):
        lines.extend(["**Languages**", "", _centered(*built_urls["language_badges"]), ""])
    lines.extend(["**Tools**", "", _centered(f"![Skill Icons]({built_urls['skillicons_url']})")])
    return "\n".join(lines)


def _render_stats(_: dict[str, Any], __: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the three-card stats table."""
    return "\n".join(
        [
            SECTION_HEADINGS["stats"],
            "",
            "<table>",
            "  <tr>",
            f"    <td style=\"border:none\" align=\"center\"><img src=\"{built_urls['stats_card_url']}\" alt=\"Stats\" /></td>",
            f"    <td style=\"border:none\" align=\"center\"><img src=\"{built_urls['top_langs_url']}\" alt=\"Top languages\" /></td>",
            f"    <td style=\"border:none\" align=\"center\"><img src=\"{built_urls['streak_url']}\" alt=\"Streak\" /></td>",
            "  </tr>",
            "</table>",
        ]
    )


def _render_contrib_graph(_: dict[str, Any], __: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the contribution graph and summary cards."""
    cards = built_urls["summary_cards_urls"]
    return "\n".join(
        [
            SECTION_HEADINGS["contrib_graph"],
            "",
            f"![Contribution Graph]({built_urls['activity_graph_url']})",
            "",
            "<table>",
            "  <tr>",
            f"    <td style=\"border:none\"><img src=\"{cards[0]}\" alt=\"Profile details\" /></td>",
            f"    <td style=\"border:none\"><img src=\"{cards[1]}\" alt=\"Repos per language\" /></td>",
            f"    <td style=\"border:none\"><img src=\"{cards[2]}\" alt=\"Most commit language\" /></td>",
            "  </tr>",
            "</table>",
        ]
    )


def _render_trophies(_: dict[str, Any], __: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the trophy section."""
    return "\n".join([SECTION_HEADINGS["trophies"], "", _centered(f"![Trophies]({built_urls['trophies_url']})")])


def _render_quote(_: dict[str, Any], __: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the quote section."""
    return "\n".join([SECTION_HEADINGS["quote"], "", _centered(f"![Quote]({built_urls['quote_url']})")])


def _render_social(context: dict[str, Any], _: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render clickable social badges."""
    badges = built_urls.get("social_badges")
    if not badges:
        return ""
    return "\n".join([SECTION_HEADINGS["social"], "", _centered(*badges)])


def _render_features(context: dict[str, Any], _: dict[str, Any], __: dict[str, Any]) -> str:
    """Render facts detected in the repository. Nothing here is guessed."""
    project = context["project"]
    features = [
        ("⚡", project.get("type"), project.get("description")),
        ("🧱", "Stack", ", ".join((project.get("stack") or [])[:6])),
        ("🏷️", "Topics", ", ".join((project.get("topics") or [])[:8])),
        ("🐳", "Docker", "Container configuration included." if project.get("has_docker") else ""),
        ("✅", "Continuous integration", "GitHub Actions workflows included." if project.get("has_ci") else ""),
        ("📦", "Latest version", project.get("version")),
    ]
    rows = [
        f"  <tr><td>{emoji}</td><td><strong>{escape(name or '')}</strong></td><td>{escape(detail)}</td></tr>"
        for emoji, name, detail in features
        if detail
    ]
    if not rows:
        return ""
    return "\n".join([SECTION_HEADINGS["features"], "", "<table>", *rows, "</table>"])


def _render_install(context: dict[str, Any], _: dict[str, Any], __: dict[str, Any]) -> str:
    """Render installation steps for project mode."""
    project = context["project"]
    steps = [f"git clone https://github.com/{context['username']}/{context['repo']}.git", f"cd {context['repo']}"]
    if project.get("install_command"):
        steps.append(project["install_command"])
    blocks = ["```bash", *steps, "```"]
    if project.get("env_vars"):
        blocks.extend(["", "Copy the example environment file and fill in your values:", ""])
        blocks.extend(["```bash", "cp .env.example .env", "```"])
    return "\n".join([SECTION_HEADINGS["install"], "", *blocks])


def _render_usage(context: dict[str, Any], _: dict[str, Any], __: dict[str, Any]) -> str:
    """Render the detected run command, or nothing when there is none."""
    run_command = context["project"].get("run_command")
    if not run_command:
        return ""
    return "\n".join([SECTION_HEADINGS["usage"], "", "```bash", run_command, "```"])


def _render_tree(context: dict[str, Any], _: dict[str, Any], __: dict[str, Any]) -> str:
    """Render the repository tree."""
    tree = context["project"].get("tree")
    if not tree:
        return ""
    return "\n".join([SECTION_HEADINGS["tree"], "", "```text", tree, "```"])


def _render_contribute(context: dict[str, Any], _: dict[str, Any], __: dict[str, Any]) -> str:
    """Render contribution steps."""
    repo_url = f"https://github.com/{context['username']}/{context['repo']}"
    return "\n".join(
        [
            SECTION_HEADINGS["contribute"],
            "",
            "1. Fork the repository.",
            f"2. Clone your fork of `{repo_url}`.",
            "3. Create a feature branch.",
            "4. Commit your changes with clear messages.",
            "5. Open a pull request.",
            "",
            "All contributions are welcome!",
        ]
    )


def _render_footer(context: dict[str, Any], built_urls: dict[str, Any]) -> str:
    """Render the closing footer block."""
    lines = [f"![Footer]({built_urls['capsule_footer_url']})"]
    if context["mode"] == "profile":
        lines.extend(["", f"![Views]({built_urls['views_counter_url']})"])
    return _centered(*lines)
