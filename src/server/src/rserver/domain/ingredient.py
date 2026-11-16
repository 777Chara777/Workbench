from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Ingredient:
    """A recipe ingredient represented by one item, a tag, or item alternatives."""

    item: str | None = None
    tag: str | None = None
    alternatives: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        sources = (
            int(self.item is not None) + int(self.tag is not None) + int(bool(self.alternatives))
        )
        if sources != 1:
            raise ValueError("Ingredient must contain exactly one of item, tag or alternatives")
        if self.item is not None and not _is_resource_location(self.item):
            raise ValueError(f"Invalid item ID: {self.item}")
        if self.tag is not None and not _is_resource_location(self.tag):
            raise ValueError(f"Invalid tag ID: {self.tag}")
        if self.alternatives and any(
            not _is_resource_location(value) for value in self.alternatives
        ):
            raise ValueError("Every ingredient alternative must be a valid item ID")


def _is_resource_location(value: str) -> bool:
    namespace, separator, path = value.partition(":")
    return bool(separator and namespace and path and " " not in value)
