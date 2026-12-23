"""Static guard on Home Assistant import paths (issue #835).

The thin HA-facing platform shells (e.g. ``ai_task.py``) subclass HA base classes
and so can only be imported with real Home Assistant installed — which the sandbox
does not have. That means a wrong HA import path in one of them is invisible to the
unit suite and only explodes at integration setup time in a user's HA, taking the
whole integration (and the panel) down.

#835 was exactly that: ``ai_task.py`` imported ``DeviceInfo`` from
``homeassistant.helpers.device_info`` — a module that does not exist in HA — so the
``ai_task`` platform failed to import, ``async_forward_entry_setups`` raised, and the
JARVIS panel disappeared after the update.

These are pure text scans of the source, so they run without HA and catch the class
of bug an import-based test cannot.
"""
import ast
import pathlib

COMPONENT = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"

# HA module paths that do not exist and must never be imported from. Extend this
# as other confirmed-bad paths turn up.
FORBIDDEN_MODULES = {
    "homeassistant.helpers.device_info",  # #835: DeviceInfo lives in device_registry/entity
}

# Where DeviceInfo really lives in HA (device_registry is the repo convention,
# see conversation.py; entity re-exports it too).
VALID_DEVICEINFO_MODULES = {
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.entity",
}


def _imports(py_path):
    """Yield (module, name) for every ``from <module> import <name>`` in a file."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                yield node.module, alias.name


def test_no_import_from_nonexistent_ha_modules():
    offenders = []
    for py in sorted(COMPONENT.rglob("*.py")):
        for module, _name in _imports(py):
            if module in FORBIDDEN_MODULES:
                offenders.append(f"{py.relative_to(COMPONENT)}: from {module} import ...")
    assert not offenders, (
        "import from a non-existent Home Assistant module (breaks setup in real HA):\n"
        + "\n".join(offenders)
    )


def test_deviceinfo_imported_from_a_real_module():
    for py in sorted(COMPONENT.rglob("*.py")):
        for module, name in _imports(py):
            if name == "DeviceInfo":
                assert module in VALID_DEVICEINFO_MODULES, (
                    f"{py.relative_to(COMPONENT)} imports DeviceInfo from {module!r}; "
                    f"use one of {sorted(VALID_DEVICEINFO_MODULES)}"
                )
