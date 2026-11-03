# Minecraft Recipe Editor & Modpack Integrator

**Minecraft Recipe Editor** is a desktop tool built for modpack creators and developers. It solves the pain of manual JSON editing, recipe conflicts, and balance issues by providing a visual, drag-and-drop workspace to manage, override, and create custom recipes across complex modded environments.

---

## Features

- 🖥️ **Visual Workspace (Dear PyGui Client):** Fast, lightweight, hardware-accelerated GUI (`recipes-client`).
- ⚡ **Backend & Asset Server (`recipes-server`):** Handles background asset extraction, JSON compilation, and recipe overrides.
- 📂 **Asset & Item Integration:** Automatically scans loaded mods/resourcepacks to extract item IDs, names, and textures.
- 🛠️ **Recipe Overhauls & Alternatives:** Easily disable conflicting recipes from different mods and replace them with balanced custom alternatives.
- 📦 **Datapack Export:** Automatically compiles your visual crafting layouts into clean, game-ready JSON files structured for modern Minecraft datapacks.
- 🛠️ **Modern Dev Stack:** Managed via `uv` workspaces with isolated packages, `ruff` linting, `pyright` type checks, and GitHub Actions CI.

---

## Workspace Structure

This repository is structured as a **`uv` Workspace** containing isolated packages for the client and server components:

```text
RecipesEditor/
├── .github/
│   └── workflows/
│       └── ci.yml             # GitHub Actions CI (Ruff, Pyright, Pytest)
├── pyproject.toml             # Workspace root configuration (uv, dev tools)
├── README.md
└── src/
    ├── client/                # recipes-client package (Dear PyGui Frontend)
    │   ├── pyproject.toml
    │   └── src/
    │       └── client/
    │           ├── __init__.py
    │           └── main.py
    ├── server/                # recipes-server package (Core Backend & Asset Parser)
    │   ├── pyproject.toml
    │   └── src/
    │       └── server/
    │           ├── __init__.py
    │           └── main.py
    ├── e2e/                   # End-to-end integration test suites
    └── tests/                 # Unit and workspace tests

```

---

## Getting Started

### Prerequisites

* Python **3.10+** (Python 3.12 recommended)
* [`uv`](https://github.com/astral-sh/uv) package and project manager

### Installation & Environment Setup

1. Clone the repository:
```bash
git clone [https://github.com/777Chara777/[name].git](https://github.com/777Chara777/[name].git)
cd minecraft-recipe-editor
```

2. Sync workspace dependencies (creates a unified `.venv`):
```bash
uv sync
```

---

## Running the Application

You can launch the client or server modules directly using `uv run`:

* **Start the Client (Dear PyGui):**
```bash
uv run client
```

*(or via module: `uv run python -m client`)*
* **Start the Asset & Logic Server:**
```bash
uv run server
```

*(or via module: `uv run python -m server`)*

---

## Development & Quality Assurance

All development tools are managed at the workspace root:

* **Lint & Format Code (Ruff):**
```bash
uv run ruff check .
uv run ruff format .
```

* **Type Check (Pyright):**
```bash
uv run pyright
```

* **Run Tests (Pytest):**
```bash
uv run pytest
```

---

## Roadmap

* [x] Monorepo restructuring (`uv` workspace with `recipes-client` & `recipes-server`)
* [x] CI pipeline setup (Ruff + Pyright + Pytest)
* [ ] Basic Shaped & Shapeless recipe management in GUI
* [ ] Mod `.jar` asset parser & static texture server engine
* [ ] Recipe Override & Invalidation Manager
* [ ] Custom Machine Templates (Furnace, Blast Furnace, modded crafting tables)

---

## Contributing

Contributions, feature requests, and bug reports are welcome! Feel free to open an issue or submit a pull request.

## License

This project is open-source under the [MIT License](https://www.google.com/search?q=LICENSE).
