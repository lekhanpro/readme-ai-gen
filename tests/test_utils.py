"""Unit tests for parsing and inference helpers."""

from __future__ import annotations

import unittest

from readme_ai_gen.utils import (
    URLParseError,
    build_repo_tree,
    detect_icons_from_context,
    detect_project_type,
    encode_badge_fragment,
    infer_install_command,
    infer_run_command,
    markdown_link_target,
    parse_bio,
    parse_github_url,
    parse_package_json,
    parse_pyproject_text,
    parse_requirements,
    pyproject_dependencies,
    pyproject_scripts,
    select_sections,
    strip_markdown_fences,
)


class GitHubUrlTestCase(unittest.TestCase):
    """The names from the URL are used in API paths, so parsing must be strict."""

    def test_accepts_profile_and_repository_urls(self) -> None:
        self.assertEqual(parse_github_url("https://github.com/octo"), ("octo", None, "profile"))
        self.assertEqual(parse_github_url("https://www.github.com/octo/my.tool.git"), ("octo", "my.tool", "project"))
        self.assertEqual(parse_github_url(" https://GitHub.com/octo/tool/tree/main?x=1#y "), ("octo", "tool", "project"))

    def test_rejects_other_hosts_and_unsafe_names(self) -> None:
        for url in (
            "",
            "github.com/octo",
            "ftp://github.com/octo",
            "https://github.com",
            "https://github.com.evil.test/octo",
            "https://github.com@evil.test/octo",
            "https://user@github.com/octo",
            "https://github.com:8080/octo",
            "https://[github.com/octo",
            "http://169.254.169.254/latest/meta-data",
            "https://github.com/../user",
            "https://github.com/octo/..",
            "https://github.com/%2e%2e/user",
            'https://github.com/x"){viewer{login}}',
            "https://github.com/octo/a%2F..%2Fb",
        ):
            with self.subTest(url=url), self.assertRaises(URLParseError):
                parse_github_url(url)


class ParsingTestCase(unittest.TestCase):
    """Manifests come from third-party repositories and may be malformed."""

    def test_invalid_manifests_become_empty(self) -> None:
        self.assertEqual(parse_package_json("{bad"), {})
        self.assertEqual(parse_package_json("[1]"), {})
        self.assertEqual(parse_package_json('﻿{"name": "x"}'), {"name": "x"})
        self.assertEqual(parse_pyproject_text("= nope"), {})

    def test_requirements_skip_options_and_urls(self) -> None:
        text = "-r base.txt\n-e .\ngit+https://x.test/y\n# note\nfoo ; python_version < '3.12'\nbar[extra]>=1  # why\nbaz @ https://x.test/z\n"
        self.assertEqual(parse_requirements(text), ["foo", "bar", "baz"])

    def test_pyproject_supports_pep621_and_poetry(self) -> None:
        pep621 = parse_pyproject_text('[project]\ndependencies = ["click>=8", "httpx[http2]"]\n[project.scripts]\ntool = "a:b"')
        poetry = parse_pyproject_text('[tool.poetry.dependencies]\npython = "^3.12"\nflask = "*"\n[tool.poetry.scripts]\nserve = "a:b"')
        self.assertEqual(pyproject_dependencies(pep621), ["click", "httpx"])
        self.assertEqual(pyproject_scripts(pep621), ["tool"])
        self.assertEqual(pyproject_dependencies(poetry), ["flask"])
        self.assertEqual(pyproject_scripts(poetry), ["serve"])

    def test_bio_matches_whole_words(self) -> None:
        bio = parse_bio("I build systems at Google. JavaScript and Node.js. Mail me@example.com or @octo-org")
        self.assertEqual(bio["stack_keywords"], ["JavaScript", "Node.js"])
        self.assertIsNone(bio["education"])
        self.assertEqual(bio["ventures"], ["octo-org"])
        self.assertEqual(parse_bio("Go developer | MS Computer Science")["education"], {"summary": "MS Computer Science"})
        self.assertEqual(parse_bio("Go developer")["stack_keywords"], ["Go"])

    def test_fences_are_only_removed_around_a_whole_document(self) -> None:
        self.assertEqual(strip_markdown_fences("```markdown\n# Title\n```"), "# Title")
        document = "```bash\nrun\n```\ntext\n```js\n1\n```"
        self.assertEqual(strip_markdown_fences(document), document)

    def test_badge_and_link_encoding(self) -> None:
        self.assertEqual(encode_badge_fragment("snake_case-1 x"), "snake__case--1_x")
        self.assertEqual(markdown_link_target("x.test/a) [b](c"), "https://x.test/a%29%20%5Bb%5D%28c")


class InferenceTestCase(unittest.TestCase):
    """Commands and labels must match what the repository contains."""

    def test_icons_do_not_match_substrings(self) -> None:
        context = {"mode": "project", "project": {"stack": ["docker", "requests", "click", "rich", "JavaScript"]}}
        self.assertEqual(detect_icons_from_context(context), ["docker", "js", "git", "github"])

    def test_project_type(self) -> None:
        self.assertEqual(detect_project_type({"files": ["src/scenarios.py"]}), "Library/SDK")
        self.assertEqual(detect_project_type({"files": ["src/main.rs"]}), "Application")
        self.assertEqual(detect_project_type({"files": ["ios", "ios/App"]}), "Mobile App")
        self.assertEqual(detect_project_type({"pyproject": {"project": {"dependencies": ["fastapi>=0.1"]}}}), "API Server")
        self.assertEqual(detect_project_type({"package_json": {"dependencies": None, "bin": {"x": "x.js"}}}), "CLI Tool")

    def test_commands_follow_lockfiles_and_entry_points(self) -> None:
        cases = [
            ({"package_json": {"scripts": {"dev": "vite"}}, "files": ["pnpm-lock.yaml"]}, "pnpm install", "pnpm run dev"),
            ({"package_json": {"name": "x"}}, "npm install", ""),
            ({"pyproject": {"project": {"name": "x"}}, "entry_points": ["tool"]}, "pip install -e .", "tool"),
            ({"pyproject": {"project": {"name": "x"}}, "files": ["uv.lock", "main.py"]}, "uv sync", "uv run python main.py"),
            ({"requirements": ["flask"], "files": ["app.py"]}, "pip install -r requirements.txt", "python app.py"),
            ({"cargo": {"package": {"name": "x"}}, "files": ["src/main.rs"]}, "cargo build --release", "cargo run"),
            ({"cargo": {"package": {"name": "x"}}, "files": ["src/lib.rs"]}, "cargo build --release", ""),
            ({"files": ["index.html"]}, "", ""),
        ]
        for project, install, run in cases:
            with self.subTest(project=project):
                self.assertEqual(infer_install_command(project), install)
                self.assertEqual(infer_run_command(project), run)

    def test_sections_are_validated_and_filtered_by_mode(self) -> None:
        self.assertEqual(select_sections(["tech", "install", "about"], "profile"), ["header", "about", "tech", "footer"])
        self.assertEqual(select_sections(["install"], "project"), ["header", "install", "footer"])
        with self.assertRaisesRegex(ValueError, "Unknown section: nope"):
            select_sections(["nope"], "project")


class RepoTreeTestCase(unittest.TestCase):
    """The tree must stay readable for repositories of any size."""

    def test_skipped_directories_hide_their_contents(self) -> None:
        self.assertEqual(build_repo_tree(["node_modules/foo/index.js", "src/a.py"]), "└── src\n    └── a.py")

    def test_large_trees_show_fewer_levels(self) -> None:
        paths = [f"src/pkg{index}/mod.py" for index in range(50)]
        lines = build_repo_tree(paths, max_lines=60).splitlines()
        self.assertEqual(len(lines), 51)
        self.assertNotIn("mod.py", "".join(lines))

    def test_wide_top_level_is_cut_with_directories_first(self) -> None:
        lines = build_repo_tree([*(f"file{index}.txt" for index in range(100)), "src/a.py"], max_lines=10).splitlines()
        self.assertEqual((len(lines), lines[0], lines[-1]), (10, "├── src", "└── ..."))


if __name__ == "__main__":
    unittest.main()
