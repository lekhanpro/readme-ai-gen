"""Unit tests for the template renderer. It must not state anything the data does not say."""

from __future__ import annotations

import unittest

from readme_ai_gen.builder import ReadmeBuilder
from readme_ai_gen.fallback import render_fallback_readme
from readme_ai_gen.utils import select_sections
from tests.test_builder import CONFIG, PROFILE_CONTEXT, PROJECT_CONTEXT


def render(context: dict, sections: list[str]) -> str:
    """Render a README for the given sections."""
    config = {**CONFIG, "sections": select_sections(sections, context["mode"])}
    return render_fallback_readme(context, config, ReadmeBuilder(context, config).build_all())


def project(**changes: object) -> dict:
    """Return a project context with changed project fields."""
    return {**PROJECT_CONTEXT, "repo": "tool", "project": {**PROJECT_CONTEXT["project"], **changes}}


class FallbackTestCase(unittest.TestCase):
    """Validate the README produced without an LLM."""

    def test_project_sections_describe_the_repository(self) -> None:
        context = project(name="tool", description="Parse <things> & stuff", run_command="tool", install_command="pip install -e .")
        output = render(context, ["about", "features", "install", "usage"])
        self.assertIn("Parse &lt;things&gt; &amp; stuff", output)
        self.assertIn("git clone https://github.com/mithun50/tool.git\ncd tool\npip install -e .", output)
        self.assertIn('stack: ["Python", "Click", "Rich"]', output)
        for claim in ("readme-gen https", "Context-first", "Web + CLI", "None", "<module>"):
            self.assertNotIn(claim, output)

    def test_sections_without_data_are_left_out(self) -> None:
        output = render(project(run_command="", description="", stack=[], version=None, has_ci=False), ["features", "usage", "tree"])
        for heading in ("# Features", "# Usage", "# Project Structure"):
            self.assertNotIn(heading, output)
        self.assertNotIn("# Ventures", render(PROFILE_CONTEXT, ["ventures"]))

    def test_opensource_uses_normalized_repositories(self) -> None:
        repo = {"name": "tool", "description": "<b>", "stars": 7, "forks": 1, "language": "Go", "owner": "Mithun50"}
        output = render({**PROFILE_CONTEXT, "pinned_repos": [], "top_repos": [repo]}, ["opensource"])
        self.assertIn("&lt;b&gt;<br/>Go · ⭐ 7 · 🍴 1 · Owner", output)
        self.assertNotIn("More contributions", output)

    def test_markdown_inside_html_is_surrounded_by_blank_lines(self) -> None:
        """GitHub shows the raw Markdown otherwise."""
        sections = ["typing", "badges", "snake", "about", "tech", "trophies", "quote", "social"]
        lines = render(PROFILE_CONTEXT, sections).splitlines()
        for index, line in enumerate(lines):
            if line in ('<div align="center">', "```js"):
                neighbour = lines[index + 1] if line.startswith("<div") else lines[index - 1]
                self.assertEqual(neighbour, "", f"line {index}: {line}")

    def test_blog_url_cannot_break_out_of_the_link(self) -> None:
        output = render({**PROFILE_CONTEXT, "blog_url": "x.test/a)![x](https://evil.test"}, ["typing"])
        self.assertNotIn("![x](https://evil.test", output)


if __name__ == "__main__":
    unittest.main()
