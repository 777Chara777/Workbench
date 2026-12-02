from rserver.workspace.overlay import Disabled, Overlay, ResourceKey


def test_disable_then_undo_restores_previous_state() -> None:
    overlay = Overlay()
    key = ResourceKey("recipe", "create:crushing/amethyst_block")
    overlay.set(key, Disabled())
    assert overlay.entries[key] == Disabled()
    overlay.undo()
    assert key not in overlay.entries
