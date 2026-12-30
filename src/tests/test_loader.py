"""Lazy loading: order, batches, one request per key and clearing."""

import threading

from rclient.loader import BATCH, LazyLoader


def _loader(asked: list[list[str]]) -> LazyLoader[str]:
    def load(keys: list[str]) -> dict[str, str | None]:
        asked.append(keys)
        return {key: None if key.startswith("no") else key.upper() for key in keys}

    return LazyLoader(load)


def test_waiting_keys_are_loaded_once_and_in_batches() -> None:
    asked: list[list[str]] = []
    loader = _loader(asked)
    got: list[str] = []
    keys = [f"k{n}" for n in range(BATCH + 1)]
    for key in [*keys, "k0"]:
        loader.want(key, got.append)

    assert got == [] and asked == []
    while loader.step():
        pass

    assert [len(batch) for batch in asked] == [BATCH, 1]
    assert got.count("K0") == 2 and len(got) == BATCH + 2


def test_a_loaded_value_is_given_at_once_and_a_missing_one_never() -> None:
    asked: list[list[str]] = []
    loader = _loader(asked)
    got: list[str] = []
    for key in ("a", "nothing"):
        loader.want(key, got.append)
    loader.step()

    loader.want("a", got.append)
    loader.want("nothing", got.append)

    assert got == ["A", "A"] and not loader.step()


def test_clearing_drops_what_was_waiting_even_during_a_load() -> None:
    got: list[str] = []
    loader: LazyLoader[str] = LazyLoader(lambda keys: (loader.clear(), {"a": "A"})[1])
    loader.want("a", got.append)

    loader.step()

    assert got == [] and loader.ready == {}


def test_a_failed_load_can_be_asked_for_again() -> None:
    answers: list[dict[str, str | None]] = [{}, {"a": "A"}]
    loader: LazyLoader[str] = LazyLoader(lambda keys: answers.pop(0))
    got: list[str] = []
    loader.want("a", got.append)
    loader.step()
    loader.want("a", got.append)
    loader.step()

    assert got == ["A"]


def test_the_thread_loads_without_being_asked_to() -> None:
    arrived = threading.Event()
    loader = _loader([])
    loader.start()

    loader.want("a", lambda _value: arrived.set())

    assert arrived.wait(5)
