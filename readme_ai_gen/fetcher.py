"""GitHub API data collection for readme-ai-gen."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx

from .config import GITHUB_API, GITHUB_GRAPHQL, LANGUAGE_COLORS, RAW_GITHUB, REQUEST_TIMEOUT, USER_AGENT
from .utils import (
    GitHubAPIError,
    as_table,
    build_repo_tree,
    decode_github_content,
    dedupe_preserve_order,
    detect_package_manager,
    detect_project_type,
    extract_env_vars,
    extract_social_links,
    infer_install_command,
    infer_language_proficiency,
    infer_run_command,
    parse_bio,
    parse_cargo_toml,
    parse_github_url,
    parse_go_mod,
    parse_make_targets,
    parse_package_json,
    parse_pyproject_text,
    parse_requirements,
    parse_setup_console_scripts,
    pyproject_dependencies,
    pyproject_scripts,
    safe_excerpt,
    years_since,
)

RATE_LIMIT_MESSAGE = "GitHub API rate limit exceeded. Add GITHUB_TOKEN to .env for 5000 req/hour"
MAX_REPO_PAGES = 5
MAX_FILE_BYTES = 512 * 1024
TREE_DEPTH = 3
PROJECT_FILES = [
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "Cargo.toml",
    "go.mod",
    "Makefile",
    ".env.example",
    "Dockerfile",
    "docker-compose.yml",
]
PINNED_REPOS_QUERY = """
query($login: String!) {
  user(login: $login) {
    pinnedItems(first: 6, types: REPOSITORY) {
      nodes {
        ... on Repository {
          name
          description
          url
          isPrivate
          stargazerCount
          forkCount
          primaryLanguage { name }
          owner { login }
          repositoryTopics(first: 5) { nodes { topic { name } } }
        }
      }
    }
  }
}
"""
CONTRIBUTIONS_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalRepositoryContributions
      contributionCalendar { totalContributions }
    }
  }
}
"""


class GitHubFetcher:
    """Fetch and normalize GitHub profile and repository data."""

    def __init__(self, url: str, token: str | None = None, *, allow_private: bool = True):
        """Parse the GitHub URL and initialize the async HTTP client.

        Set allow_private to False when the caller is not the owner of the token, so that
        repositories only the token can see are reported as not found.
        """
        username, repo, mode = parse_github_url(url)
        self.url = url.rstrip("/")
        self.username = username
        self.repo = repo
        self.mode = mode
        self.token = token
        self.allow_private = allow_private
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.client = httpx.AsyncClient(
            headers=headers,
            timeout=REQUEST_TIMEOUT,
            follow_redirects=True,  # renamed users and repositories answer with a 301
            max_redirects=3,
        )
        self.status_callback: Callable[[str], None] | None = None
        self._profile_cache: dict[str, Any] | None = None
        self._repos_cache: list[dict[str, Any]] | None = None
        self._repo_metadata_cache: dict[str, Any] | None = None
        self._readme_path = "README.md"

    async def __aenter__(self) -> GitHubFetcher:
        """Return the fetcher for async context manager usage."""
        return self

    async def __aexit__(self, *_: object) -> None:
        """Close the async HTTP client when leaving a context manager."""
        await self.close()

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self.client.aclose()

    def _notify(self, message: str) -> None:
        """Emit progress updates when a callback is registered."""
        if self.status_callback:
            self.status_callback(message)

    async def _send(self, request: httpx.Request, missing_ok: tuple[int, ...] = (), *, limit: int | None = None) -> httpx.Response | None:
        """Send a request and turn failures into GitHubAPIError. Return None for missing_ok statuses.

        With a limit, at most that many bytes of the body are kept and the rest is not downloaded.
        """
        try:
            response = await self.client.send(request, stream=limit is not None)
            if limit is not None:
                response = await self._read_limited(response, limit)
        except httpx.RequestError as exc:
            raise GitHubAPIError("Could not reach GitHub API. Check your internet connection.") from exc

        status = response.status_code
        if status in missing_ok:
            return None
        if status == 404:
            raise self._not_found()
        if status == 401:
            raise GitHubAPIError("Invalid GitHub token. Check GITHUB_TOKEN in .env", status_code=401)
        if status == 429 or (
            status == 403
            and (response.headers.get("x-ratelimit-remaining") == "0" or "rate limit" in response.text.lower())
        ):
            raise GitHubAPIError(RATE_LIMIT_MESSAGE, status_code=429)
        if not response.is_success:
            raise GitHubAPIError(f"GitHub returned HTTP {status} for {self.url}", status_code=status)
        return response

    @staticmethod
    async def _read_limited(response: httpx.Response, limit: int) -> httpx.Response:
        """Read the start of a streamed response and close the connection."""
        body = bytearray()
        try:
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) >= limit:
                    break
        finally:
            await response.aclose()
        headers = {name: value for name, value in response.headers.items() if name not in {"content-encoding", "content-length"}}
        return httpx.Response(response.status_code, headers=headers, content=bytes(body[:limit]), request=response.request)

    def _not_found(self) -> GitHubAPIError:
        """Build the error for a repository or user that does not exist or is not visible."""
        return GitHubAPIError(f"Repository/user not found at {self.url}", status_code=404)

    async def _request_json(self, url: str, *, missing_ok: tuple[int, ...] = ()) -> Any:
        """Perform a JSON request against the GitHub API."""
        response = await self._send(self.client.build_request("GET", url), missing_ok)
        return self._decode_json(response) if response else None

    async def _request_raw_text(self, url: str) -> str | None:
        """Fetch the start of a file from raw.githubusercontent.com, or None when it does not exist."""
        request = self.client.build_request("GET", url)
        if not self.allow_private:
            request.headers.pop("Authorization", None)
        response = await self._send(request, (404,), limit=MAX_FILE_BYTES)
        return response.text if response else None

    async def _graphql(self, query: str) -> dict[str, Any]:
        """Execute a GitHub GraphQL query for the requested user."""
        if not self.token:
            raise GitHubAPIError("GitHub GraphQL requires GITHUB_TOKEN.", status_code=401)
        body = {"query": query, "variables": {"login": self.username}}
        response = await self._send(self.client.build_request("POST", GITHUB_GRAPHQL, json=body))
        payload = self._decode_json(response)
        if payload.get("errors") or not (payload.get("data") or {}).get("user"):
            raise GitHubAPIError("GitHub GraphQL request failed.")
        return payload["data"]

    @staticmethod
    def _decode_json(response: httpx.Response) -> Any:
        """Decode a JSON body, reporting anything else as an API failure."""
        try:
            return response.json()
        except ValueError as exc:
            raise GitHubAPIError("GitHub returned an unreadable response.") from exc

    async def fetch_all(self) -> dict[str, Any]:
        """Fetch the full context dict consumed by the builder and generator."""
        try:
            self._notify("Fetching GitHub profile...")
            profile_task = asyncio.create_task(self.fetch_user_profile())
            self._notify("Fetching public repositories...")
            repos_task = asyncio.create_task(self.fetch_all_repos())
            self._notify("Fetching organizations...")
            orgs_task = asyncio.create_task(self.fetch_organizations())
            profile, repos, orgs = await asyncio.gather(profile_task, repos_task, orgs_task)
            self._profile_cache = profile
            self._repos_cache = repos

            repo_contents: dict[str, Any] | None = None
            project_context: dict[str, Any] | None = None
            if self.mode == "project":
                self._notify("Fetching repository metadata...")
                repo_metadata = await self.fetch_repo_metadata()
                self._notify("Scanning repository contents...")
                repo_contents = await self.fetch_repo_contents()
                project_context = self._build_project_context(repo_metadata, repo_contents)

            self._notify("Analyzing languages, pinned repos and contributions...")
            pinned_repos, languages, contribution, social_links = await asyncio.gather(
                self.fetch_pinned_repos(),
                self.fetch_language_breakdown(),
                self.fetch_contribution_data(),
                self.fetch_social_links(),
            )

            self._notify("Fetching existing README...")
            existing_readme = await self.fetch_existing_readme()

            total_stars = sum(int(repo.get("stargazers_count") or 0) for repo in repos)
            top_repos = [self._summarize_repo(repo) for repo in self._top_repositories(repos)]
            all_topics = dedupe_preserve_order(
                topic
                for repo in repos
                for topic in (repo.get("topics") or [])
            )
            context = {
                "mode": self.mode,
                "username": self.username,
                "repo": self.repo,
                "display_name": profile.get("name") or self.username,
                "bio": profile.get("bio") or "",
                "bio_parsed": parse_bio(profile.get("bio")),
                "location": profile.get("location") or "",
                "blog_url": profile.get("blog") or None,
                "company": profile.get("company") or None,
                "years_on_github": years_since(profile.get("created_at")),
                "avatar_url": profile.get("avatar_url") or "",
                "public_repos": int(profile.get("public_repos") or 0),
                "followers": int(profile.get("followers") or 0),
                "following": int(profile.get("following") or 0),
                "total_stars": total_stars,
                "total_commits": contribution.get("totalCommitContributions", 0),
                "total_prs": contribution.get("totalPullRequestContributions", 0),
                "total_issues": contribution.get("totalIssueContributions", 0),
                "pinned_repos": pinned_repos,
                "top_repos": top_repos,
                "all_topics": all_topics,
                "languages": languages,
                "social_links": social_links,
                "orgs": orgs,
                "project": project_context,
                "existing_readme": existing_readme,
                "has_pypi": self._mentions(repos, "pypi"),
                "has_npm": self._mentions(repos, "npm"),
                "repo_files": (repo_contents or {}).get("tree_paths", []),
                "repo_readme_excerpt": safe_excerpt(existing_readme),
            }
            return context
        finally:
            await self.close()

    async def fetch_user_profile(self) -> dict[str, Any]:
        """Fetch the user's public profile."""
        url = f"{GITHUB_API}/users/{self.username}"
        return await self._request_json(url)

    async def fetch_pinned_repos(self) -> list[dict[str, Any]]:
        """Fetch pinned repositories, falling back to top-starred repos when needed."""
        if self._repos_cache is None:
            self._repos_cache = await self.fetch_all_repos()

        if self.token:
            try:
                payload = await self._graphql(PINNED_REPOS_QUERY)
                return [
                    {
                        "name": node.get("name"),
                        "description": node.get("description") or "",
                        "url": node.get("url"),
                        "stars": int(node.get("stargazerCount") or 0),
                        "forks": int(node.get("forkCount") or 0),
                        "language": (node.get("primaryLanguage") or {}).get("name"),
                        "topics": [item["topic"]["name"] for item in node.get("repositoryTopics", {}).get("nodes", [])],
                        "owner": (node.get("owner") or {}).get("login", self.username),
                    }
                    for node in payload["user"]["pinnedItems"]["nodes"]
                    if node and (self.allow_private or not node.get("isPrivate"))
                ]
            except GitHubAPIError:
                pass

        return [self._summarize_repo(repo) for repo in self._top_repositories(self._repos_cache)]

    async def fetch_all_repos(self) -> list[dict[str, Any]]:
        """Fetch the user's public repositories, up to 500."""
        repos: list[dict[str, Any]] = []
        for page in range(1, MAX_REPO_PAGES + 1):
            url = f"{GITHUB_API}/users/{self.username}/repos?per_page=100&sort=updated&page={page}"
            batch = await self._request_json(url)
            repos.extend(batch)
            if len(batch) < 100:
                break
        return repos

    async def fetch_language_breakdown(self) -> dict[str, dict[str, Any]]:
        """Aggregate language bytes for the repository, or across the user's top repositories."""
        if self.mode == "project":
            urls = [f"{GITHUB_API}/repos/{self.username}/{self.repo}/languages"]
        else:
            if self._repos_cache is None:
                self._repos_cache = await self.fetch_all_repos()
            urls = [
                f"{GITHUB_API}/repos/{(repo.get('owner') or {}).get('login', self.username)}/{repo['name']}/languages"
                for repo in self._top_repositories(self._repos_cache, limit=10)
                if repo.get("name")
            ]
        payloads = await asyncio.gather(*(self._request_json(url, missing_ok=(404,)) for url in urls))

        aggregate_bytes: dict[str, int] = {}
        repo_presence: dict[str, int] = {}
        for payload in payloads:
            for language, byte_count in (payload or {}).items():
                aggregate_bytes[language] = aggregate_bytes.get(language, 0) + int(byte_count)
                repo_presence[language] = repo_presence.get(language, 0) + 1

        total_bytes = sum(aggregate_bytes.values()) or 1
        breakdown: dict[str, dict[str, Any]] = {}
        for language, byte_count in sorted(aggregate_bytes.items(), key=lambda item: item[1], reverse=True):
            presence_percent = (repo_presence[language] / len(urls)) * 100
            breakdown[language] = {
                "percent": round((byte_count / total_bytes) * 100, 1),
                "proficiency": infer_language_proficiency(presence_percent),
                "hex": LANGUAGE_COLORS.get(language, "A855F7"),
            }
        return breakdown

    async def fetch_contribution_data(self) -> dict[str, Any]:
        """Fetch contribution statistics from GitHub GraphQL, or zeroes without access."""
        try:
            payload = await self._graphql(CONTRIBUTIONS_QUERY)
            return payload["user"]["contributionsCollection"]
        except GitHubAPIError:
            return {
                "totalCommitContributions": 0,
                "totalPullRequestContributions": 0,
                "totalIssueContributions": 0,
                "totalRepositoryContributions": 0,
                "contributionCalendar": {"totalContributions": 0},
            }

    async def fetch_organizations(self) -> list[dict[str, Any]]:
        """Fetch organizations the user belongs to."""
        url = f"{GITHUB_API}/users/{self.username}/orgs"
        payload = await self._request_json(url, missing_ok=(404,)) or []
        return [
            {
                "login": org.get("login"),
                "description": org.get("description") or "",
                "avatar_url": org.get("avatar_url") or "",
            }
            for org in payload
        ]

    async def fetch_social_links(self) -> dict[str, str]:
        """Extract social links from the fetched profile payload."""
        if not self._profile_cache:
            self._profile_cache = await self.fetch_user_profile()
        return extract_social_links(self._profile_cache)

    async def fetch_repo_contents(self) -> dict[str, Any]:
        """Fetch repository file contents and a shallow directory tree for project mode."""
        if self.mode != "project" or not self.repo:
            return {}
        # One recursive call instead of one per directory. An empty repository answers 404 or 409.
        url = f"{GITHUB_API}/repos/{self.username}/{self.repo}/git/trees/HEAD?recursive=1"
        listing = await self._request_json(url, missing_ok=(404, 409)) or {}
        entries = [entry for entry in listing.get("tree") or [] if entry.get("path")]
        blobs = {
            entry["path"].lower(): entry["path"]
            for entry in entries
            if entry.get("type") == "blob" and int(entry.get("size") or 0) <= MAX_FILE_BYTES
        }
        self._readme_path = blobs.get("readme.md", self._readme_path)
        contents = await asyncio.gather(
            *(self._fetch_repo_file(blobs[path.lower()]) for path in PROJECT_FILES if path.lower() in blobs)
        )
        found = iter(contents)
        return {
            "files": {path: next(found) if path.lower() in blobs else None for path in PROJECT_FILES},
            "has_ci": any(path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml")) for path in blobs),
            "tree_paths": [entry["path"] for entry in entries if entry["path"].count("/") < TREE_DEPTH],
        }

    async def fetch_repo_metadata(self) -> dict[str, Any]:
        """Fetch repository metadata, latest release, and last commit date."""
        if self.mode != "project" or not self.repo:
            return {}
        repo_url = f"{GITHUB_API}/repos/{self.username}/{self.repo}"
        payload = await self._request_json(repo_url)
        if payload.get("private") and not self.allow_private:
            raise self._not_found()
        release_url = f"{GITHUB_API}/repos/{self.username}/{self.repo}/releases/latest"
        latest_release = await self._request_json(release_url, missing_ok=(404,)) or {}
        commits_url = f"{GITHUB_API}/repos/{self.username}/{self.repo}/commits?per_page=1"
        commits = await self._request_json(commits_url, missing_ok=(404, 409)) or []
        payload["latest_release"] = latest_release.get("tag_name")
        payload["last_commit_date"] = (
            ((commits[0].get("commit") or {}).get("author") or {}).get("date")
            if commits
            else None
        )
        self._repo_metadata_cache = payload
        return payload

    async def fetch_existing_readme(self) -> str | None:
        """Fetch the existing README from raw.githubusercontent.com when available."""
        candidates: list[tuple[str, str]] = []
        if self.mode == "project" and self.repo:
            metadata = self._repo_metadata_cache or await self.fetch_repo_metadata()
            branches = [metadata.get("default_branch") or "main", "main", "master"]
            candidates = [(self.repo, branch) for branch in dedupe_preserve_order(branches)]
        else:
            candidates = [(self.username, branch) for branch in ["main", "master"]]

        for repo_name, branch in candidates:
            raw_url = f"{RAW_GITHUB}/{self.username}/{repo_name}/{quote(branch)}/{self._readme_path}"
            text = await self._request_raw_text(raw_url)
            if text:
                return text
        return None

    async def _fetch_repo_file(self, path: str) -> str | None:
        """Fetch and decode a single repository file from the contents API."""
        url = f"{GITHUB_API}/repos/{self.username}/{self.repo}/contents/{quote(path, safe='/')}"
        payload = await self._request_json(url, missing_ok=(404,))
        if not payload or isinstance(payload, list):
            return None
        return decode_github_content(payload)

    def _build_project_context(self, metadata: dict[str, Any], repo_contents: dict[str, Any]) -> dict[str, Any]:
        """Normalize project-specific metadata into the shared context format."""
        files = repo_contents.get("files") or {}
        package_json = parse_package_json(files["package.json"]) if files.get("package.json") else {}
        pyproject = parse_pyproject_text(files["pyproject.toml"]) if files.get("pyproject.toml") else {}
        cargo = parse_cargo_toml(files["Cargo.toml"]) if files.get("Cargo.toml") else {}
        go_mod = parse_go_mod(files["go.mod"]) if files.get("go.mod") else {}
        requirements = parse_requirements(files["requirements.txt"]) if files.get("requirements.txt") else []
        entry_points = pyproject_scripts(pyproject)
        if files.get("setup.py"):
            entry_points.extend(parse_setup_console_scripts(files["setup.py"]))
        make_targets = parse_make_targets(files["Makefile"]) if files.get("Makefile") else []
        env_vars = extract_env_vars(files[".env.example"]) if files.get(".env.example") else []

        project_data = {
            "name": metadata.get("name") or self.repo,
            "package_json": package_json,
            "pyproject": pyproject,
            "cargo": cargo,
            "go_mod": go_mod,
            "requirements": requirements,
            "setup_py": files.get("setup.py"),
            "entry_points": entry_points,
            "make_targets": make_targets,
            "files": repo_contents.get("tree_paths") or [],
        }
        project_type = detect_project_type(project_data)
        project_data["type"] = project_type

        npm_dependencies = [
            *as_table(package_json, "dependencies"),
            *(name for name in as_table(package_json, "devDependencies") if not name.startswith("@types/")),
        ]
        stack = dedupe_preserve_order(
            [metadata.get("language"), *npm_dependencies, *requirements, *pyproject_dependencies(pyproject)]
        )
        known = {item.lower() for item in stack}
        stack.extend(topic for topic in metadata.get("topics") or [] if topic.lower() not in known)

        python_project = as_table(pyproject, "project")
        cargo_package = as_table(cargo, "package")
        runtime_version = _first_string(
            python_project.get("requires-python"),
            as_table(package_json, "engines").get("node"),
            go_mod.get("go_version"),
            cargo_package.get("rust-version"),
        )
        version = _first_string(
            metadata.get("latest_release"),
            package_json.get("version"),
            python_project.get("version"),
            cargo_package.get("version"),
        )
        license_name = (metadata.get("license") or {}).get("name") or "No license specified"
        description = _first_string(
            metadata.get("description"),
            package_json.get("description"),
            python_project.get("description"),
            cargo_package.get("description"),
        )
        return {
            "name": metadata.get("name") or self.repo,
            "description": description or "",
            "version": version,
            "license": license_name,
            "topics": metadata.get("topics") or [],
            "type": project_type,
            "stack": stack[:12],
            "install_command": infer_install_command(project_data),
            "run_command": infer_run_command(project_data),
            "env_vars": env_vars,
            "has_docker": bool(files.get("Dockerfile") or files.get("docker-compose.yml")),
            "has_ci": bool(repo_contents.get("has_ci")),
            "open_issues": int(metadata.get("open_issues_count") or 0),
            "watchers": int(metadata.get("watchers_count") or 0),
            "last_commit_date": metadata.get("last_commit_date") or "",
            "stars": int(metadata.get("stargazers_count") or 0),
            "default_branch": metadata.get("default_branch") or "main",
            "runtime_version": runtime_version,
            "package_manager": detect_package_manager(project_data),
            "tree": build_repo_tree(repo_contents.get("tree_paths") or []),
            "entry_points": entry_points,
        }

    def _top_repositories(self, repos: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
        """Return the most starred repositories, ignoring forks unless there is nothing else."""
        candidates = [repo for repo in repos if not repo.get("fork")] or repos
        return sorted(candidates, key=lambda repo: int(repo.get("stargazers_count") or 0), reverse=True)[:limit]

    @staticmethod
    def _mentions(repos: list[dict[str, Any]], word: str) -> bool:
        """Return True when a repository name or topic refers to the word."""
        return any(
            word in (repo.get("name") or "").lower() or word in (topic.lower() for topic in repo.get("topics") or [])
            for repo in repos
        )

    def _summarize_repo(self, repo: dict[str, Any]) -> dict[str, Any]:
        """Normalize a REST repository payload into the shape used by the renderers."""
        return {
            "name": repo.get("name"),
            "description": repo.get("description") or "",
            "url": repo.get("html_url"),
            "stars": int(repo.get("stargazers_count") or 0),
            "forks": int(repo.get("forks_count") or 0),
            "language": repo.get("language"),
            "topics": repo.get("topics") or [],
            "owner": (repo.get("owner") or {}).get("login") or self.username,
        }


def _first_string(*values: Any) -> str | None:
    """Return the first non-empty string, skipping tables such as Cargo's version.workspace."""
    return next((value for value in values if isinstance(value, str) and value), None)
