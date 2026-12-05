"""Real recipes of Create add-ons, Farmer's Delight and others, kept as regression tests.

The files in fixtures/addons were saved from a real modpack with the `samples` command.
"""

import json
from pathlib import Path

import pytest

from rserver.integrations.check import check_recipe
from rserver.integrations.loader import load_builtins

REGISTRY = load_builtins()
FIXTURES = sorted((Path(__file__).parent / "fixtures" / "addons").rglob("*.json"))


def test_the_real_addon_samples_are_present() -> None:
    assert len(FIXTURES) >= 25, "copy the samples into src/tests/fixtures/addons/"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: f"{path.parent.name}/{path.name}")
def test_a_real_recipe_has_no_issues(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    spec = REGISTRY.spec_for(data["type"])

    assert spec is not None, f"{data['type']} is not described"
    assert check_recipe(spec, data, REGISTRY) == []


def test_every_described_type_has_a_unique_owner() -> None:
    types = [type_id for i in REGISTRY.integrations for type_id in i.recipe_types]

    assert len(types) == len(set(types))
    assert len(types) >= 35
