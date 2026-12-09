# Minecraft Modpack Workbench

**Minecraft Modpack Workbench** is an offline-first tool designed for modpack creators and server administrators. Instead of manually hunting down item IDs, guessing undocumented mod recipe schemas, and hand-writing datapack JSONs, Workbench lets you inspect, validate, override, and disable recipes and tags safely—exporting clean datapack changes ready for `/reload`.

---

## Key Features

- **Mod & Datapack Discovery:** Automatically scans server directories (`mods/` for Fabric, Forge, NeoForge, including nested JARs) and world datapacks (`<world>/datapacks/`), classifying files (`disabled`, `override`, `added`, `stale`, `unknown_mod`, `invalid`) and detecting shadowed recipes.
- **Data-Driven Mod Integrations:** Recipe schemas are defined in declarative JSON files rather than hardcoded. Includes 35+ built-in recipe types (Vanilla, Create & addons, Farmer's Delight, etc.) and supports custom descriptions loaded in priority order:
  1. Built-in definitions
  2. User config directory (`%APPDATA%\Workbench\integrations` on Windows, `~/.config/workbench/integrations` on Linux/macOS, or `WORKBENCH_CONFIG_DIR`)
  3. Server directory (`<server>/workbench/integrations`)
- **Tag Inspection & Merging:** Reads tags from mods, nested JARs, and datapacks, resolving load-order merging, `replace: true` overrides, nested tag references, missing required references, and dependency cycles (`tags list`, `tags show`).
- **Validation & Safe Fixes:** Validates recipes against integration schemas and mod item resources (`check`), suggests fixes for item ID typos, and applies safe automated repairs (`check --fix`).
- **Non-Destructive Overlay & Export:** Modifies, disables, or restores recipes (`disable`, `edit`, `restore`, `list`) via an overlay layer that preserves unknown fields and loader conditions (such as `fabric:load_conditions` or `porting_lib:conditional`) without touching original mod JARs. Supports live server reloads via RCON (`--reload`).
- **Decoupled Architecture:** Core logic lives in a structured service layer (`Project`, `queries`, `changes`) powering both the CLI and Protocol v2 handlers, laying the groundwork for the Dear PyGui desktop client.

---

## Workspace Structure

This repository is organized as a **`uv` Workspace** with separate packages for the server/core engine and the GUI client:

```text
Workbench/
├── .github/
│   └── workflows/             # GitHub Actions CI (Ruff, Pyright, Pytest)
├── docs/
│   ├── VISION.md              # Project vision, architecture & roadmap
│   └── INTEGRATIONS.md        # Guide for writing custom recipe integrations
├── pyproject.toml             # Workspace root configuration (uv, dev tools)
├── README.md
└── src/
    ├── client/                # recipes-client package (Dear PyGui frontend)
    ├── server/                # recipes-server package (core engine, CLI, protocol & integrations)
    ├── e2e/                   # End-to-end test suite
    └── tests/                 # Unit and integration tests
```

---

## Getting Started

### Prerequisites

- **Python 3.14+** (Python 3.14 recommended)
- **[`uv`](https://github.com/astral-sh/uv)** package and workspace manager
- *(Optional)* **[`mise`](https://mise.jdx.dev/)** for running unified project tasks (`mise check`)

### Installation

1. Clone the repository:
   ```bash
   git clone https://github.com/777Chara777/Workbench.git
   cd Workbench
   ```

2. Sync workspace dependencies:
   ```bash
   uv sync
   ```

---

## Usage (CLI)

Run commands against your Minecraft server root directory using `uv run server`:

### Inspecting & Checking Recipes
```bash
# Validate all recipes against mod integrations and item resources
uv run server check "path/to/server"

# Apply safe automated fixes (e.g. item ID typos)
uv run server check "path/to/server" --fix

# Search recipes by item, mod, or type
uv run server find "path/to/server" --item "create:brass_ingot"

# Inspect a specific recipe
uv run server show "path/to/server" "create:mixing/brass_ingot"
```

### Managing Recipe Overrides
```bash
# Disable a recipe in a target datapack
uv run server disable "path/to/server" "create:mixing/brass_ingot"

# Restore a modified or disabled recipe back to its original state
uv run server restore "path/to/server" "create:mixing/brass_ingot"

# List active overlay changes
uv run server list "path/to/server"
```

### Working with Tags
```bash
# List discovered tags (filter by text or namespace)
uv run server tags list "path/to/server" ingots

# Show resolved items, sources, nested tags, and issues for a tag
uv run server tags show "path/to/server" "#c:ingots/iron" --sources
```

### Custom Mod Integrations
```bash
# List loaded integration definitions and their sources
uv run server integrations list "path/to/server"

# Validate a custom integration JSON file
uv run server integrations validate mymod.json
```

*(See [`docs/INTEGRATIONS.md`](docs/INTEGRATIONS.md) for the full integration schema specification.)*

---

## Development & Quality Assurance

All checks can be run via `mise` or directly with `uv`:

```bash
# Run full check suite (format, lint, typecheck, tests)
mise check
```

Or run individual tools manually:

```bash
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run pytest
```

---

## Roadmap

- [x] `uv` monorepo workspace (`recipes-client` & `recipes-server`) & CI pipeline (`ruff`, `pyright`, `pytest`)
- [x] Mod & datapack discovery with recipe status classification and shadowing detection
- [x] Declarative recipe integration schema (35+ types) + external user/server integration folders & CLI validator
- [x] Non-destructive Overlay export (`disable`, `edit`, `restore`, `list`) & RCON `--reload`
- [x] Decoupled service layer (`Project`, `queries`, `changes`) & Protocol v2 foundation
- [x] Tag discovery, load-order merging, and inspection (`tags list`, `tags show`)
- [ ] Tag editing via Overlay & recipe tag validation in `check`
- [ ] Full Protocol & transport layer (in-process & network `server serve`)
- [ ] Dear PyGui desktop application (recipe browser, visual editor, machine templates & item textures)
- [ ] Standalone executable builds

---

## Contributing

Contributions, bug reports, and custom mod integration schemas are welcome! Feel free to open an issue or submit a pull request against `develop`.

## License

This project is open-source under the [MIT License](LICENSE).