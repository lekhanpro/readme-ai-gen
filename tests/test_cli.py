"""Tests for the command line interface with fake upstreams."""

from __future__ import annotations

import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pyperclip
from click.testing import CliRunner, Result

from readme_ai_gen.cli import main
from tests.support import FakeGitHub, fake_http

REPO_URL = "https://github.com/octo/tool"
MARKDOWN = "# Tool\n\nSee [/docs](x) and [docs](y)"


class CliTestCase(unittest.TestCase):
    """Validate output handling and error reporting."""

    def run_cli(self, *args: str, env: dict[str, str] | None = None) -> Result:
        """Run the CLI in an empty directory with only the given settings."""
        github = FakeGitHub()
        self.llm_hosts: list[str] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            if request.url.host in {"api.github.com", "raw.githubusercontent.com"}:
                return github(request)
            self.llm_hosts.append(request.url.host)
            return httpx.Response(200, json={"choices": [{"message": {"content": MARKDOWN}}]})

        with (
            tempfile.TemporaryDirectory() as folder,
            contextlib.chdir(folder),
            patch.dict(os.environ, env or {}, clear=True),
            patch("readme_ai_gen.cli.load_dotenv"),
            fake_http(upstream),
        ):
            result = CliRunner().invoke(main, [REPO_URL, *args])
            self.written = {path.name: path.read_text(encoding="utf-8") for path in Path().iterdir()}
        return result

    def test_writes_the_readme(self) -> None:
        result = self.run_cli("--output", "OUT.md", env={"GROQ_API_KEY": "x"})
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self.written, {"OUT.md": MARKDOWN})

    def test_uses_the_provider_that_has_a_key(self) -> None:
        self.run_cli(env={"OPENAI_API_KEY": "x"})
        self.assertEqual(self.llm_hosts, ["api.openai.com"])

    def test_dry_run_prints_markdown_literally(self) -> None:
        result = self.run_cli("--dry-run", env={"GROQ_API_KEY": "x"})
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("See [/docs](x) and [docs](y)", result.output)
        self.assertEqual(self.written, {})

    def test_errors_exit_with_one_and_a_message(self) -> None:
        for args, env, message in (
            ((), {}, "No API key found"),
            (("--sections", "nope"), {"GROQ_API_KEY": "x"}, "Unknown section: nope"),
            (("--output", "missing/OUT.md"), {"GROQ_API_KEY": "x"}, "No such file or directory"),
            ((), {"DEFAULT_LLM": "nope"}, "DEFAULT_LLM must be one of"),
        ):
            with self.subTest(message=message):
                result = self.run_cli(*args, env=env)
                self.assertEqual(result.exit_code, 1)
                self.assertIn(message, result.output)

    def test_clipboard_failure_keeps_the_file(self) -> None:
        with patch("pyperclip.copy", side_effect=pyperclip.PyperclipException("no clipboard")):
            result = self.run_cli("--copy", env={"GROQ_API_KEY": "x"})
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("no clipboard", result.output)
        self.assertIn("README.md", self.written)


if __name__ == "__main__":
    unittest.main()
