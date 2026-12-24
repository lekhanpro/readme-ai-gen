<div align="center">

# readme-ai-gen

**AI-powered GitHub README generator with live preview studio**

[![Live Demo](https://img.shields.io/badge/Live%20Demo-readme--ai--gen.vercel.app-8b5cf6?style=for-the-badge&logo=vercel&logoColor=white)](https://readme-ai-gen.vercel.app)
[![GitHub](https://img.shields.io/badge/GitHub-lekhanpro%2Freadme--ai--gen-181717?style=for-the-badge&logo=github)](https://github.com/lekhanpro/readme-ai-gen)
[![License](https://img.shields.io/badge/License-MIT-06b6d4?style=for-the-badge)](LICENSE)

<br />

Paste a GitHub profile or repository URL, choose your visual direction, and generate a polished README — powered by NVIDIA, Groq, Gemini, or OpenAI.

<br />

</div>

## About

**readme-ai-gen** is a full-stack README generation studio that combines GitHub API data, deterministic asset builders, and LLM backends to produce production-ready READMEs.

It ships as both a **web studio** (deployed on Vercel) and a **Python CLI** — use whichever fits your workflow.

**Live at** [readme-ai-gen.vercel.app](https://readme-ai-gen.vercel.app)

### Key capabilities

- **Auto-detects** profile vs project mode from the GitHub URL
- **Reads the repository** — manifests, lockfiles, languages and the file tree decide the install command, run command, stack and badges
- **4 LLM providers** — NVIDIA, Groq, Gemini, OpenAI
- **3 content presets** — Minimal, Showcase, Full
- **Live preview** — toggle between markdown source and rendered output
- **Full customization** — accent colors, header styles, animations, fonts, badge styles, stats themes, section toggles
- **Deterministic assets** — all badge, widget, and image URLs are built without LLM hallucination
- **Copy & download** — grab the markdown or save as `README.md` directly
- **Template fallback** — when the web studio has no key for a provider, or the provider fails, it builds the README from a template and says so

## Tech Stack

| Layer | Stack |
|-------|-------|
| Frontend | Vanilla HTML/CSS/JS, Inter + JetBrains Mono, dark glassmorphism UI |
| Backend | Python 3.11+, async/await, httpx, Vercel serverless functions |
| LLM | NVIDIA NIM, Groq, Google Gemini, OpenAI |
| Deploy | [Vercel](https://readme-ai-gen.vercel.app) |

## Getting Started

### Prerequisites

- Python 3.11+
- At least one LLM API key (NVIDIA, Groq, Gemini, or OpenAI) for the CLI
- `GITHUB_TOKEN` (optional, recommended for higher rate limits)

### Installation

```bash
git clone https://github.com/lekhanpro/readme-ai-gen.git
cd readme-ai-gen
pip install -e .
```

### Environment setup

```bash
cp .env.example .env
```

Add at least one LLM key to `.env`:

| Variable | Service | Default model |
|----------|---------|---------------|
| `NVIDIA_API_KEY` | NVIDIA NIM | `qwen/qwen4-35b-a3b` |
| `GROQ_API_KEY` | Groq | `openai/gpt-oss-120b` |
| `GEMINI_API_KEY` | Google Gemini | `gemini-3.8-flash` |
| `OPENAI_API_KEY` | OpenAI | `gpt-6-luna` |

`GITHUB_TOKEN` is optional. It raises the GitHub limit from 60 to 5000 requests per hour and adds pinned repos and contribution counts.

Providers retire models regularly. Set `NVIDIA_MODEL`, `GROQ_MODEL`, `GEMINI_MODEL` or `OPENAI_MODEL` to use another one. Set `DEFAULT_LLM` to pick the default provider, otherwise the CLI uses the first one that has a key.

## Usage

### Web Studio

Visit [readme-ai-gen.vercel.app](https://readme-ai-gen.vercel.app) — no setup required. It only reads public repositories.

To run it locally after the installation above:

```bash
python scripts/dev_server.py
```

Then open <http://127.0.0.1:3000>. The server reads the same `.env` file.

### CLI

```bash
# Interactive mode (only the URL is given)
readme-gen https://github.com/lekhanpro

# Profile README with full options
readme-gen https://github.com/lekhanpro \
  --mode profile \
  --color A855F7 \
  --header venom \
  --animation twinkling \
  --font "JetBrains Mono" \
  --stats-theme radical \
  --badge-style for-the-badge \
  --height 200 \
  --sections typing,badges,snake,about,ventures,opensource,tech,stats,contrib_graph,trophies,quote,social \
  --icons py,ts,js,react,fastapi,docker,git,linux \
  --llm gemini \
  --output ./README.md

# Project README
readme-gen https://github.com/lekhanpro/readme-ai-gen \
  --mode project \
  --color 06B6D4

# Dry run (preview only)
readme-gen https://github.com/lekhanpro/readme-ai-gen --mode project --dry-run
```

### CLI Flags

| Flag | Values |
|------|--------|
| `--mode` | `auto`, `profile`, `project` |
| `--color` | Hex color (e.g. `A855F7`) or theme name (e.g. `purple`) |
| `--header` | `venom`, `waving`, `soft`, `rect`, `cylinder`, `slice`, `shark`, `egg` |
| `--animation` | `twinkling`, `fadeIn`, `scaleIn`, `blink`, `blinking` |
| `--font` | `JetBrains Mono`, `Fira Code`, `Orbitron`, `Space Mono`, etc. |
| `--stats-theme` | `radical`, `tokyonight`, `dracula`, `midnight-purple`, `synthwave`, `github_dark` |
| `--badge-style` | `for-the-badge`, `flat-square`, `flat`, `plastic` |
| `--sections` | Comma-separated section names |
| `--icons` | Comma-separated tech icon slugs |
| `--llm` | `nvidia`, `groq`, `gemini`, `openai` |
| `--height` | Header height in pixels |
| `--output` | Output file path, `./README.md` by default. An existing file is overwritten |
| `--copy` | Copy to clipboard |
| `--dry-run` | Preview without writing |

## Project Structure

```
readme-ai-gen/
├── index.html              # Web studio (single page)
├── app.js                  # Client-side logic
├── styles.css              # Dark glassmorphism theme
├── api/
│   └── generate.py         # Vercel serverless endpoint
├── scripts/
│   └── dev_server.py       # Local server for the web studio
├── readme_ai_gen/          # Python package
│   ├── builder.py          # Deterministic asset URL builder
│   ├── cli.py              # CLI interface
│   ├── config.py           # Constants & configuration
│   ├── fetcher.py          # GitHub API data fetcher
│   ├── generator.py        # LLM prompt & generation
│   ├── renderer.py         # Orchestrates fetch → build → generate
│   ├── fallback.py         # Template used without an LLM
│   └── utils.py            # Utilities
├── tests/                  # Unit tests (no network access)
├── vercel.json             # Vercel limits and security headers
├── pyproject.toml          # Python project metadata
├── uv.lock                 # Locked dependency versions
└── .env.example            # Environment template
```

## Testing

```bash
python -m unittest discover -s tests
```

CI also runs the linter. With [uv](https://docs.astral.sh/uv/): `uv sync && uv run ruff check .`

## License

[MIT](LICENSE)

---

<div align="center">

Built by [@lekhanpro](https://github.com/lekhanpro)

</div>
