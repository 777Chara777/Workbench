"""The recipe list of the window: filters, pages and what the server offers to filter by."""

from protocol.recipes import RecipeListData
from rclient.browser import ANY, PAGE_SIZE, Browser, options
from rclient.launch import in_process
from rclient.session import Session

RECIPE = {"type": "create:pressing", "ingredients": [{"item": "a:b"}], "results": [{"item": "a:c"}]}


def test_only_chosen_filters_are_sent_and_they_restart_paging() -> None:
    browser = Browser(offset=200)

    browser.set_filter("namespace", "create")
    browser.set_filter("query", "  iron ")

    assert browser.params() == {
        "namespace": "create",
        "query": "iron",
        "offset": 0,
        "limit": PAGE_SIZE,
    }


def test_pages_stop_at_both_ends() -> None:
    browser = Browser(total=PAGE_SIZE + 1)

    assert not browser.turn(-1)
    assert browser.turn(1) and browser.offset == PAGE_SIZE
    assert not browser.turn(1)


def test_the_list_offers_every_mod_and_type_whatever_is_filtered(modpack) -> None:
    modpack.add_mod("create", {"create:a": RECIPE, "other:b": {"type": "other:machine"}})
    session = Session(in_process())
    session.open(str(modpack.root))
    browser = Browser()
    browser.set_filter("namespace", "other")

    data = session.recipes(browser.params())

    assert [r.recipe_id for r in data.recipes] == ["other:b"]
    assert options(data.namespaces) == [ANY, "create", "other"]
    assert options(data.recipe_types) == [ANY, "create:pressing", "other:machine"]
    assert browser.received(data) == "1-1 of 1"


def test_an_empty_answer_says_so() -> None:
    data = RecipeListData(
        total=0, offset=0, limit=PAGE_SIZE, recipes=[], namespaces={}, recipe_types={}
    )

    assert Browser().received(data) == "No recipes match"
