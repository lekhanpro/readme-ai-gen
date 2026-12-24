"""Unit tests for GitHub data fetching orchestration."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

import httpx

from readme_ai_gen.fetcher import MAX_FILE_BYTES, GitHubFetcher
from readme_ai_gen.utils import GitHubAPIError
from tests.support import FakeGitHub, fake_http


class FetcherTestCase(unittest.IsolatedAsyncioTestCase):
    """Validate fetcher orchestration and fallback behavior."""

    async def test_fetch_all_profile_mode_shapes_context(self) -> None:
        """Profile mode should aggregate repo, language, and social metadata."""
        fetcher = GitHubFetcher("https://github.com/mithun50")
        fetcher.fetch_user_profile = AsyncMock(
            return_value={
                "name": "Mithun Gowda",
                "bio": "Python engineer building tools.",
                "location": "India",
                "blog": "https://mithungowda.in",
                "company": "@openverse",
                "created_at": "2018-01-01T00:00:00Z",
                "avatar_url": "https://example.com/avatar.png",
                "public_repos": 5,
                "followers": 10,
                "following": 2,
            }
        )
        repos = [
            {"name": "one", "stargazers_count": 5, "topics": ["pypi"], "owner": {"login": "mithun50"}},
            {"name": "two", "stargazers_count": 3, "topics": [], "owner": {"login": "mithun50"}},
        ]
        fetcher.fetch_all_repos = AsyncMock(return_value=repos)
        fetcher.fetch_organizations = AsyncMock(return_value=[{"login": "openverse", "description": "OSS"}])
        fetcher.fetch_pinned_repos = AsyncMock(return_value=[{"name": "one", "stars": 5, "forks": 1, "language": "Python"}])
        fetcher.fetch_language_breakdown = AsyncMock(return_value={"Python": {"percent": 100.0, "proficiency": "Expert", "hex": "3776AB"}})
        fetcher.fetch_contribution_data = AsyncMock(
            return_value={
                "totalCommitContributions": 25,
                "totalPullRequestContributions": 7,
                "totalIssueContributions": 2,
            }
        )
        fetcher.fetch_social_links = AsyncMock(return_value={"portfolio": "mithungowda.in"})
        fetcher.fetch_existing_readme = AsyncMock(return_value="# Existing")
        fetcher.close = AsyncMock()

        context = await fetcher.fetch_all()

        self.assertEqual(context["mode"], "profile")
        self.assertEqual(context["display_name"], "Mithun Gowda")
        self.assertEqual(context["total_stars"], 8)
        self.assertTrue(context["has_pypi"])
        self.assertEqual(context["social_links"]["portfolio"], "mithungowda.in")

    async def test_fetch_all_project_mode_adds_project_context(self) -> None:
        """Project mode should include normalized repository metadata."""
        fetcher = GitHubFetcher("https://github.com/mithun50/readme-ai-gen")
        fetcher.fetch_user_profile = AsyncMock(
            return_value={
                "name": "Mithun Gowda",
                "bio": "Python engineer.",
                "location": "India",
                "created_at": "2018-01-01T00:00:00Z",
                "avatar_url": "https://example.com/avatar.png",
                "public_repos": 5,
                "followers": 10,
                "following": 2,
            }
        )
        fetcher.fetch_all_repos = AsyncMock(return_value=[])
        fetcher.fetch_organizations = AsyncMock(return_value=[])
        fetcher.fetch_pinned_repos = AsyncMock(return_value=[])
        fetcher.fetch_language_breakdown = AsyncMock(return_value={})
        fetcher.fetch_contribution_data = AsyncMock(return_value={})
        fetcher.fetch_social_links = AsyncMock(return_value={})
        fetcher.fetch_repo_metadata = AsyncMock(return_value={"name": "readme-ai-gen"})
        fetcher.fetch_repo_contents = AsyncMock(return_value={"tree_paths": []})
        fetcher._build_project_context = lambda metadata, contents: {"name": "readme-ai-gen", "type": "CLI Tool"}
        fetcher.fetch_existing_readme = AsyncMock(return_value=None)
        fetcher.close = AsyncMock()

        context = await fetcher.fetch_all()

        self.assertEqual(context["mode"], "project")
        self.assertEqual(context["project"]["type"], "CLI Tool")
        self.assertEqual(context["repo"], "readme-ai-gen")

    async def test_fetch_pinned_repos_falls_back_to_top_starred_repos(self) -> None:
        """Pinned repos should sort by stargazers when GraphQL is unavailable."""
        fetcher = GitHubFetcher("https://github.com/mithun50")
        fetcher._repos_cache = [
            {"name": "low", "stargazers_count": 1, "forks_count": 0, "owner": {"login": "mithun50"}},
            {"name": "high", "stargazers_count": 10, "forks_count": 1, "owner": {"login": "mithun50"}},
        ]
        result = await fetcher.fetch_pinned_repos()
        self.assertEqual(result[0]["name"], "high")

    async def test_fetch_contribution_data_without_token_returns_zeroes(self) -> None:
        """Contribution queries should degrade gracefully without GraphQL access."""
        fetcher = GitHubFetcher("https://github.com/mithun50")
        payload = await fetcher.fetch_contribution_data()
        self.assertEqual(payload["totalCommitContributions"], 0)
        await fetcher.close()


class FetcherRequestTestCase(unittest.IsolatedAsyncioTestCase):
    """Validate the requests sent to GitHub and how its answers are handled."""

    async def fetch(self, github: FakeGitHub, url: str = "https://github.com/octo/tool", **options: object) -> dict:
        """Fetch a context from the fake GitHub."""
        with fake_http(github):
            return await GitHubFetcher(url, **options).fetch_all()

    async def test_project_context_comes_from_the_repository(self) -> None:
        github = FakeGitHub(
            description="A tool",
            files={
                "pyproject.toml": '[project]\nname = "tool"\nversion = "2.0"\ndependencies = ["click>=8"]\n[project.scripts]\ntool = "a:b"',
                "Readme.md": "# Hi",
                ".github/workflows/ci.yml": "",
                "a/b/c/d/deep.py": "",
            },
        )
        context = await self.fetch(github)
        project = context["project"]
        self.assertEqual((project["type"], project["run_command"], project["version"]), ("CLI Tool", "tool", "2.0"))
        self.assertEqual(project["stack"], ["Python", "click"])
        self.assertTrue(project["has_ci"])
        self.assertEqual(list(context["languages"]), ["Python", "CSS", "Makefile"])
        self.assertNotIn("deep.py", project["tree"])
        self.assertIn("/octo/tool/main/Readme.md", [request.url.path for request in github.requests])

    async def test_workspace_versions_and_null_fields_are_ignored(self) -> None:
        github = FakeGitHub(files={"package.json": '{"dependencies": null, "engines": "x"}', "Cargo.toml": "[package]\nversion.workspace = true"})
        self.assertIsNone((await self.fetch(github))["project"]["version"])

    async def test_empty_repository(self) -> None:
        github = FakeGitHub()
        github.overrides["/repos/octo/tool/commits"] = httpx.Response(409)
        github.overrides["/repos/octo/tool/git/trees/HEAD"] = httpx.Response(409)
        self.assertEqual((await self.fetch(github))["project"]["tree"], "")

    async def test_renamed_repository_is_followed(self) -> None:
        github = FakeGitHub(description="Moved")
        moved = httpx.Response(301, headers={"Location": "https://api.github.com/repositories/1"}, json={"message": "Moved Permanently"})
        github.overrides["/repos/octo/tool"] = moved
        github.overrides["/repositories/1"] = httpx.Response(200, json=github.metadata)
        self.assertEqual((await self.fetch(github))["project"]["description"], "Moved")

    async def test_private_repository_needs_permission(self) -> None:
        self.assertEqual((await self.fetch(FakeGitHub(private=True), token="t"))["project"]["name"], "tool")
        with self.assertRaises(GitHubAPIError) as caught:
            await self.fetch(FakeGitHub(private=True), token="t", allow_private=False)
        self.assertEqual(caught.exception.status_code, 404)

    async def test_token_is_not_sent_for_raw_files_when_private_access_is_off(self) -> None:
        for allow_private in (True, False):
            github = FakeGitHub()
            await self.fetch(github, "https://github.com/octo", token="t", allow_private=allow_private)
            raw = [request for request in github.requests if request.url.host == "raw.githubusercontent.com"]
            self.assertTrue(raw)
            self.assertEqual(all("Authorization" in request.headers for request in raw), allow_private)

    async def test_download_of_a_huge_readme_stops_at_the_limit(self) -> None:
        sent = 0

        async def body():
            nonlocal sent
            for _ in range(100):
                sent += 64 * 1024
                yield b"x" * (64 * 1024)

        github = FakeGitHub()
        github.overrides["/octo/octo/main/README.md"] = httpx.Response(200, content=body())
        context = await self.fetch(github, "https://github.com/octo")
        self.assertEqual(len(context["existing_readme"]), MAX_FILE_BYTES)
        self.assertLessEqual(sent, MAX_FILE_BYTES + 64 * 1024)

    async def test_repositories_are_paginated_and_forks_ignored(self) -> None:
        pages = {
            "1": [{"name": f"fork{index}", "fork": True, "stargazers_count": 1, "owner": {"login": "octo"}} for index in range(100)],
            "2": [{"name": "own", "stargazers_count": 5, "owner": {"login": "octo"}}],
        }
        github = FakeGitHub()

        def upstream(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/users/octo/repos":
                return httpx.Response(200, json=pages[request.url.params["page"]])
            return github(request)

        with fake_http(upstream):
            context = await GitHubFetcher("https://github.com/octo").fetch_all()
        self.assertEqual(context["total_stars"], 105)
        self.assertEqual([repo["name"] for repo in context["top_repos"]], ["own"])


if __name__ == "__main__":
    unittest.main()
