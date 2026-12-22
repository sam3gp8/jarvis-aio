"""M15 — to-do / shopping lists (lists.py + the offline local_engine intents).

JARVIS reads and edits the household's Home Assistant ``todo.*`` lists. A list is
data, driven through the native todo.* services; add and read also work offline.
On by default. These tests stub a todo backend (FakeHass records calls and serves
todo.get_items responses).
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def lists(load):
    return load("lists")


class _TodoServices:
    """Records todo.* calls and serves get_items from an in-memory backend."""

    def __init__(self, items_by_entity):
        self.calls = []
        self._items = {k: list(v) for k, v in (items_by_entity or {}).items()}

    async def async_call(self, domain, service, data=None, blocking=False,
                         return_response=False, **kw):
        self.calls.append((domain, service, dict(data or {})))
        if service == "get_items":
            eid = (data or {}).get("entity_id")
            return {eid: {"items": list(self._items.get(eid, []))}}
        return None


def _hass(todo, cfg=None):
    """FakeHass with todo.* entities and a todo backend. `todo` maps entity_id →
    (friendly_name, [items]); `cfg` seeds runtime_config so _opt sees it."""
    h = FakeHass()
    items = {}
    for eid, (fname, its) in todo.items():
        h.states.set(eid, str(len(its)), friendly_name=fname)
        items[eid] = its
    h._services = _TodoServices(items)
    if cfg:
        h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


def _item(summary, status="needs_action", uid=None):
    return {"summary": summary, "status": status, "uid": uid or ("uid-" + summary)}


# ── enable switch ──────────────────────────────────────────────────────────────

def test_enabled_by_default(lists):
    assert lists.lists_enabled(_hass({})) is True


def test_can_be_turned_off(lists):
    assert lists.lists_enabled(_hass({}, {"lists_enabled": False})) is False


async def test_off_blocks_every_op(lists):
    h = _hass({"todo.shopping": ("Shopping", [])}, {"lists_enabled": False})
    for res in (await lists.read_list(h), await lists.add_item(h, "milk"),
                await lists.complete_item(h, "milk"), await lists.remove_item(h, "milk")):
        assert "error" in res and h._services.calls == []


# ── resolving a list ────────────────────────────────────────────────────────────

def test_single_list_is_the_default(lists):
    h = _hass({"todo.shopping": ("Shopping", [])})
    assert lists.resolve_list(h, None) == "todo.shopping"


def test_resolve_by_name_and_trailing_list_word(lists):
    h = _hass({"todo.shopping_list": ("Shopping List", []),
               "todo.chores": ("Chores", [])})
    assert lists.resolve_list(h, "shopping") == "todo.shopping_list"
    assert lists.resolve_list(h, "shopping list") == "todo.shopping_list"
    assert lists.resolve_list(h, "chores") == "todo.chores"


def test_no_match_does_not_guess(lists):
    h = _hass({"todo.shopping": ("Shopping", []), "todo.chores": ("Chores", [])})
    assert lists.resolve_list(h, "garage") is None       # ambiguous/none → ask
    assert lists.resolve_list(h, None) is None            # 2 lists, no name → ask


def test_no_lists_at_all(lists):
    h = _hass({})
    res_sync = lists.resolve_list(h, "shopping")
    assert res_sync is None


# ── add ─────────────────────────────────────────────────────────────────────────

async def test_add_item(lists):
    h = _hass({"todo.shopping": ("Shopping", [])})
    res = await lists.add_item(h, "milk")
    assert res.get("success") is True and res.get("added") == "milk"
    adds = [c for c in h._services.calls if c[1] == "add_item"]
    assert adds == [("todo", "add_item", {"entity_id": "todo.shopping", "item": "milk"})]


async def test_add_needs_an_item(lists):
    h = _hass({"todo.shopping": ("Shopping", [])})
    res = await lists.add_item(h, "   ")
    assert "error" in res and h._services.calls == []


async def test_add_unknown_list_errors_and_lists_options(lists):
    h = _hass({"todo.shopping": ("Shopping", []), "todo.chores": ("Chores", [])})
    res = await lists.add_item(h, "milk", "garage")
    assert "error" in res and "Shopping" in res["error"] and "Chores" in res["error"]
    assert h._services.calls == []


# ── read (pending only) ─────────────────────────────────────────────────────────

async def test_read_list_pending_only(lists):
    h = _hass({"todo.shopping": ("Shopping", [
        _item("milk"), _item("bread", status="completed"), _item("eggs")])})
    res = await lists.read_list(h, "shopping")
    assert res.get("success") is True
    assert res["items"] == ["milk", "eggs"]        # completed item excluded
    assert res["count"] == 2


async def test_read_empty_list(lists):
    h = _hass({"todo.shopping": ("Shopping", [])})
    res = await lists.read_list(h)
    assert res.get("success") is True and res["items"] == [] and res["count"] == 0


# ── complete / remove (match by summary → uid) ──────────────────────────────────

async def test_complete_item_by_summary(lists):
    h = _hass({"todo.shopping": ("Shopping", [_item("milk", uid="U1"), _item("eggs")])})
    res = await lists.complete_item(h, "milk")
    assert res.get("success") is True
    upd = [c for c in h._services.calls if c[1] == "update_item"]
    assert upd == [("todo", "update_item",
                    {"entity_id": "todo.shopping", "item": "U1", "status": "completed"})]


async def test_complete_unknown_item_errors(lists):
    h = _hass({"todo.shopping": ("Shopping", [_item("milk")])})
    res = await lists.complete_item(h, "caviar")
    assert "error" in res
    assert [c for c in h._services.calls if c[1] == "update_item"] == []


async def test_remove_item_by_summary(lists):
    h = _hass({"todo.shopping": ("Shopping", [_item("milk", uid="U9")])})
    res = await lists.remove_item(h, "milk")
    assert res.get("success") is True
    rem = [c for c in h._services.calls if c[1] == "remove_item"]
    assert rem == [("todo", "remove_item", {"entity_id": "todo.shopping", "item": "U9"})]


# ── manage dispatch ─────────────────────────────────────────────────────────────

async def test_manage_dispatches_actions(lists):
    h = _hass({"todo.shopping": ("Shopping", [_item("milk")])})
    assert (await lists.manage(h, action="read"))["success"] is True
    assert (await lists.manage(h, action="add", item="bread"))["success"] is True
    assert (await lists.manage(h, action="complete", item="milk"))["success"] is True
    assert "error" in await lists.manage(h, action="frobnicate", item="x")


# ── offline path (local_engine) — add + read work with the cloud down ───────────

async def test_offline_add_and_read(load):
    le = load("local_engine")
    h = _hass({"todo.shopping_list": ("Shopping List", [])})
    r = await le._try_list_command(h, "add milk to the shopping list")
    assert r is not None and r.success
    assert any(c[1] == "add_item" and c[2].get("item") == "milk" for c in h._services.calls)

    h2 = _hass({"todo.shopping_list": ("Shopping List", [_item("milk"), _item("eggs")])})
    r2 = await le._try_list_command(h2, "what's on the shopping list")
    assert r2 is not None and r2.success
    assert "milk" in r2.text and "eggs" in r2.text


async def test_offline_ignores_non_list_commands(load):
    le = load("local_engine")
    h = _hass({"todo.shopping_list": ("Shopping List", [])})
    # No "list" keyword → not a list command; must fall through (return None).
    assert await le._try_list_command(h, "read my email") is None
    assert await le._try_list_command(h, "turn on the kitchen light") is None
    assert h._services.calls == []
