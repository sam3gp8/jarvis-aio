"""Test harness for the JARVIS integration.

The linchpin is sequencing: the cores do `from homeassistant.core import ...`
at import time, so faithful stubs must be installed into sys.modules BEFORE any
test imports the integration. conftest.py is imported before collection, so the
module-level work here runs first.

The integration modules are loaded under a SYNTHETIC package `jc` whose __path__
points at the component directory — never the real `jarvis_component` package,
whose __init__.py would drag in the whole integration (config flow, setup, …).
"""
from __future__ import annotations

import datetime as _dt
import gc
import importlib.util
import os
import pathlib
import sqlite3
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(__file__))  # make fakes.py importable here

# ── Hermetic config dir ───────────────────────────────────────────────────────
# JARVIS's sync-only path helper (paths.py) falls back to /config when it has no
# live hass. In a dev container that /config is the OWNER'S LIVE Home Assistant
# config, so a unit test that imports jarvis_config / output_gate for real would
# read the household's actual config.json (enforce flags on) and output_mutes.json
# (all:true) — the exact state leaks into "off by default" / shadow assertions and
# makes the in-container suite spuriously red. Point the fallback at an empty temp
# dir so unit tests see DEFAULTS, reproducing clean-CI behaviour regardless of the
# host. Set before any `jc.*` module (and thus `paths`) is imported. Integration
# tests pass a real hass, which always wins over this fallback, so they're
# unaffected. (Audit 2026-10, recommendation #1.)
os.environ["JARVIS_CONFIG_DIR"] = tempfile.mkdtemp(prefix="jarvis-test-config-")


# ── 1. Install faithful-but-minimal Home Assistant stubs ──────────────────────
def _install_ha_stubs() -> None:
    if "homeassistant.core" in sys.modules:
        return

    core = types.ModuleType("homeassistant.core")

    class HomeAssistant:  # only a type reference for annotations
        pass

    class Event:
        def __init__(self, event_type="", data=None):
            self.event_type = event_type
            self.data = data or {}

    class State:
        def __init__(self, entity_id, state, attributes=None):
            self.entity_id = entity_id
            self.state = state
            self.attributes = attributes or {}

    class ServiceCall:  # type reference only (camera.py annotations)
        def __init__(self, domain="", service="", data=None):
            self.domain = domain
            self.service = service
            self.data = data or {}

    def callback(func):
        # Mirror HA: tag the function so is_callback()/thread-safety checks can
        # tell a loop-safe listener from one HA would dispatch to an executor.
        func._hass_callback = True
        return func

    core.HomeAssistant = HomeAssistant
    core.Event = Event
    core.State = State
    core.ServiceCall = ServiceCall
    core.callback = callback

    dt = types.ModuleType("homeassistant.util.dt")
    dt.utcnow = lambda: _dt.datetime.now(_dt.timezone.utc)
    dt.now = lambda tz=None: _dt.datetime.now(tz)
    dt.as_local = lambda v: v
    dt.parse_datetime = lambda s: None
    util = types.ModuleType("homeassistant.util")
    util.dt = dt

    er = types.ModuleType("homeassistant.helpers.entity_registry")
    dr = types.ModuleType("homeassistant.helpers.device_registry")
    er.async_get = lambda hass: types.SimpleNamespace(
        entities={}, async_get=lambda eid: None)
    dr.async_get = lambda hass: types.SimpleNamespace(devices={})
    areg = types.ModuleType("homeassistant.helpers.area_registry")
    areg.async_get = lambda hass: types.SimpleNamespace(
        areas={}, async_list_areas=lambda: [], async_get_area=lambda aid: None)
    ac = types.ModuleType("homeassistant.helpers.aiohttp_client")
    ac.async_get_clientsession = lambda hass: None
    net = types.ModuleType("homeassistant.helpers.network")
    net.get_url = lambda hass, **kw: "http://127.0.0.1:8123"
    # agent.py imports this at module level; without the stub, agent only
    # loads if a file that happens to stub it runs first (order-dependent
    # partial-module trap — the loader caches half-executed modules).
    llm_mod = types.ModuleType("homeassistant.helpers.llm")
    llm_mod.async_get_api = lambda *a, **k: None
    llm_mod.ToolInput = type("ToolInput", (), {
        "__init__": lambda self, tool_name="", tool_args=None:
            (setattr(self, "tool_name", tool_name),
             setattr(self, "tool_args", tool_args or {}), None)[-1]})
    helpers = types.ModuleType("homeassistant.helpers")
    helpers.entity_registry = er
    helpers.device_registry = dr
    helpers.area_registry = areg
    helpers.aiohttp_client = ac
    helpers.network = net

    # Repairs: enough surface for repair_notices to import + be monkeypatched.
    ireg = types.ModuleType("homeassistant.helpers.issue_registry")
    ireg.async_create_issue = lambda *a, **k: None
    ireg.async_delete_issue = lambda *a, **k: None
    ireg.IssueSeverity = types.SimpleNamespace(
        ERROR="error", WARNING="warning", CRITICAL="critical")
    helpers.issue_registry = ireg

    cfg = types.ModuleType("homeassistant.config_entries")
    cfg.ConfigEntry = type("ConfigEntry", (), {})

    components = types.ModuleType("homeassistant.components")
    comp_camera = types.ModuleType("homeassistant.components.camera")

    async def _stub_get_image(hass, entity_id, timeout=10):
        return None
    comp_camera.async_get_image = _stub_get_image
    components.camera = comp_camera

    # The image domain's in-process helper (image.* twin of camera's), used by
    # floorplan_import's robust fetch path (#405).
    comp_image = types.ModuleType("homeassistant.components.image")
    comp_image.async_get_image = _stub_get_image
    components.image = comp_image

    const = types.ModuleType("homeassistant.const")
    const.__getattr__ = lambda name: name  # any HA const → its own name

    ha = types.ModuleType("homeassistant")
    ha.core, ha.util, ha.helpers, ha.config_entries, ha.const = (
        core, util, helpers, cfg, const)

    for name, mod in {
        "homeassistant": ha,
        "homeassistant.core": core,
        "homeassistant.util": util,
        "homeassistant.util.dt": dt,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.entity_registry": er,
        "homeassistant.helpers.device_registry": dr,
        "homeassistant.helpers.area_registry": areg,
        "homeassistant.helpers.aiohttp_client": ac,
        "homeassistant.helpers.network": net,
        "homeassistant.helpers.llm": llm_mod,
        "homeassistant.helpers.issue_registry": ireg,
        "homeassistant.config_entries": cfg,
        "homeassistant.const": const,
        "homeassistant.components": components,
        "homeassistant.components.camera": comp_camera,
        "homeassistant.components.image": comp_image,
    }.items():
        sys.modules[name] = mod


_install_ha_stubs()


# ── 2. Synthetic package + stubs for the I/O siblings ─────────────────────────
ROOT = pathlib.Path(__file__).resolve().parents[1]
COMP = ROOT / "custom_components" / "jarvis"

if "jc" not in sys.modules:
    _pkg = types.ModuleType("jc")
    _pkg.__path__ = [str(COMP)]
    sys.modules["jc"] = _pkg

    # websocket.jarvis_log is called lazily for logging — no-op it.
    _ws = types.ModuleType("jc.websocket")
    _ws.jarvis_log = lambda *a, **k: None
    sys.modules["jc.websocket"] = _ws

    # directive_helper pulls in const/config_entries to build prompts; stub the
    # one function reasoning_loop imports so we don't load that whole chain.
    _dh = types.ModuleType("jc.directive_helper")
    _dh.build_system_prompt = lambda *a, **k: "You are JARVIS. Respond with JSON only."
    sys.modules["jc.directive_helper"] = _dh

def _load(modname: str):
    """Import a component module under the synthetic `jc` package, so its
    relative imports (`from .websocket import …`, `from . import reasoning_cache`)
    resolve to our `jc.*` stubs and to single shared instances.

    Flat modules (`load("scheduler")`) are loaded as plain `jc.<name>` modules
    whose __package__ is "jc", so `from . import X` resolves to jc.X via the jc
    package __path__ — we deliberately do NOT pass submodule_search_locations for
    them, which would create duplicate copies that defeat monkeypatching.

    Subpackage modules (`load("kernel.ledger")`, or the "/"-spelled
    `load("kernel/ledger")`) are supported too: the intermediate package
    (`jc.kernel`) is registered with a real __path__ so the leaf's own relative
    imports (`from . import persistence`, `from ..sqlite_utils import …`) resolve
    against the component tree. This is what the kernel subpackage needs."""
    dotted = modname.replace("/", ".")
    key = f"jc.{dotted}"
    if key in sys.modules:
        return sys.modules[key]
    parts = dotted.split(".")
    # Register any intermediate subpackages (e.g. jc.kernel) with a real __path__
    # so the leaf module's relative imports resolve.
    for depth in range(1, len(parts)):
        pkgname = "jc." + ".".join(parts[:depth])
        if pkgname not in sys.modules:
            pkg = types.ModuleType(pkgname)
            pkg.__path__ = [str(COMP.joinpath(*parts[:depth]))]
            sys.modules[pkgname] = pkg
    leaf_path = COMP.joinpath(*parts).with_suffix(".py")
    spec = importlib.util.spec_from_file_location(key, leaf_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


# ── 3. Fixtures ───────────────────────────────────────────────────────────────
import pytest  # noqa: E402
from fakes import FakeHass, FakeProvider  # noqa: E402


# Leaf config/secret/path accessors that tests routinely stub per-test via
# `monkeypatch.setitem(sys.modules, "jc.<name>", stub)`, and which a live module
# (e.g. modes.mode_allows_auto_actions → _cfg → `from . import jarvis_config`)
# may import for real from an unrelated earlier test. Once imported for real the
# `jc.<name>` attribute is pinned on the package, so a later test's sys.modules
# stub is bypassed by `from . import <name>` (which returns the attribute). The
# autouse fixture unloads exactly these after each test — both the package
# attribute and the sys.modules entry, so `from . import <name>` falls back to the
# stub and `monkeypatch.setattr("jc.<name>.x", …)` re-imports and re-binds cleanly.
# Deliberately narrow: a blanket unload of every `jc.*` sibling would reset modules
# other tests rely on being cached across the session.
_JC_PER_TEST_RESET = ("jarvis_config", "ha_secrets", "paths", "driving_mode")


@pytest.fixture(autouse=True)
def _reset_jc_stub_siblings():
    """Unload the per-test-stubbed config/secret/path siblings (see note above) so
    one test's live `from . import X` cannot pin `jc.X` and defeat a later test's
    `monkeypatch.setitem(sys.modules, "jc.X", stub)`."""
    yield
    pkg = sys.modules.get("jc")
    for name in _JC_PER_TEST_RESET:
        if pkg is not None:
            try:
                delattr(pkg, name)
            except AttributeError:
                pass
        sys.modules.pop(f"jc.{name}", None)


@pytest.fixture(autouse=True)
def _close_sqlite_connections():
    """Ensure SQLite connections are closed before garbage collection runs."""
    yield
    connections = [
        obj for obj in gc.get_objects() if isinstance(obj, sqlite3.Connection)
    ]
    for conn in connections:
        try:
            conn.close()
        except Exception:
            pass
    gc.collect()


@pytest.fixture(autouse=True)
def _reset_package_monitor():
    """Give each test a clean package_monitor. Its per-camera state and the
    announcement cooldown / dedupe caches are module globals that otherwise leak
    between tests — notably the delivery-wide message dedupe (``_SPOKEN_MSG_CD``),
    which would suppress a later test's identical announcement."""
    def _reset():
        mod = sys.modules.get("jc.package_monitor")
        if mod is None:
            return
        for attr in ("_STATE", "_ANNOUNCE_CD", "_SPOKEN_MSG_CD", "_MAILBOX_CD",
                     "_IN_FLIGHT", "_LAST_SWEEP_TS"):
            try:
                getattr(mod, attr).clear()
            except Exception:
                pass
    _reset()
    yield
    _reset()


@pytest.fixture(autouse=True)
def _reset_situation_store():
    """Give each test a clean kernel situation store.

    ``SituationManager`` instances are built lazily and cached on module globals
    (``hazard_situation._mgr`` / ``delivery_situation._mgr`` /
    ``intrusion._situation_mgr``) that persist for the whole session, and they all
    point at the single shared ``JARVIS_CONFIG_DIR`` ``situations.db``. Without
    this, one test's episodes leak into another's durable *reads* — e.g. the
    freeze/intrusion situation-enforce consumers (R2c/R3c) that now read the store
    back would see a prior test's open episode. Reset the cached managers + their
    episode-id caches and remove the shared db file, before and after each test."""
    def _reset():
        for modname, attrs in (
            ("hazard_situation", {"_mgr": None, "_freeze_situation_id": None}),
            ("delivery_situation", {"_mgr": None, "_delivery_situation_ids": {}}),
            ("intrusion", {"_situation_mgr": None, "_situation_id": None}),
        ):
            mod = sys.modules.get(f"jc.{modname}")
            if mod is None:
                continue
            for attr, val in attrs.items():
                try:
                    setattr(mod, attr, {} if isinstance(val, dict) else None)
                except Exception:
                    pass
        cfg = os.environ.get("JARVIS_CONFIG_DIR", "")
        if cfg:
            try:
                for p in pathlib.Path(cfg).rglob("situations.db*"):
                    try:
                        p.unlink()
                    except OSError:
                        pass
                # Ensure the situations.db parent dir exists: persistence.connect
                # does a bare sqlite3.connect() which fails if the dir is missing,
                # and a situation write is best-effort (swallowed), so a missing
                # dir would silently drop the episode a durable-read test relies on.
                (pathlib.Path(cfg) / "jarvis").mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
        # Repair a bare `jc.kernel` stub. `_load("kernel.situation")` registers the
        # intermediate `jc.kernel` as a bare package (just __path__, no
        # __init__.py), so a later production `from .kernel import SituationManager`
        # (in the situation consumers' _get_manager) would ImportError and the
        # best-effort write would be swallowed. Populate the export to mirror the
        # real package — only when the stub is present and missing it.
        kpkg = sys.modules.get("jc.kernel")
        if kpkg is not None and not hasattr(kpkg, "SituationManager"):
            try:
                kpkg.SituationManager = _load("kernel.situation").SituationManager
            except Exception:
                pass
    _reset()
    yield
    _reset()


@pytest.fixture
def load():
    """Return the component-module loader (call as load('cognitive_core'))."""
    return _load


@pytest.fixture
def fake_hass():
    """A fresh fake Home Assistant core (named `fake_hass` to avoid colliding
    with pytest-homeassistant-custom-component's real `hass` fixture used in
    tests/integration/)."""
    return FakeHass()


@pytest.fixture
def provider_factory():
    return FakeProvider


@pytest.fixture
def cognitive_core():
    return _load("cognitive_core")


@pytest.fixture
def reasoning_loop():
    return _load("reasoning_loop")


@pytest.fixture
def connectivity():
    return _load("connectivity")
