"""Read machine templates: built in, from the user folder, from the server folder."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from protocol.templates import MachineTemplate

BUILTIN_DIR = Path(__file__).parent / "builtins"


@dataclass
class Templates:
    by_type: dict[str, MachineTemplate] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def load_templates(folders: list[Path]) -> Templates:
    """A later folder wins for a recipe type. A broken file is reported and skipped."""
    found = Templates()
    for folder in [BUILTIN_DIR, *folders]:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            try:
                template = MachineTemplate.model_validate_json(path.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeDecodeError, ValidationError) as exc:
                found.problems.append(f"{path}: {exc}")
                continue
            for recipe_type in template.recipe_types:
                found.by_type[recipe_type] = template
    return found
