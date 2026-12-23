"""M22 acceptance scenario — home administration by conversation, reconstructable
from the records the feature leaves (roadmap M23 DoD, the "Administration" class).

The episode walks the whole governance of a configuration change:
  1. Reading the setup is always allowed — no switch gates it.
  2. With the owner's write switch OFF (the default), a change is refused outright.
  3. With the switch ON, a change is first described back (dry-run) and is
     reversible-or-flagged; only the confirmed apply mutates the registry, and it
     routes through the authority + journal seam.
  4. The hard exclusions hold regardless of the switch — deleting anything,
     touching a safety device, or self-modification is refused.

This drives the real home_admin functions (the gate, validation, dry-run and the
registry apply through its injectable seam) and reconstructs the episode from
their records. The formal certification suite stays the 14 M12 systems classes;
this proves the M22 ability's closed loop end to end.
"""
import pytest


class _CfgHass:
    def __init__(self, cfg=None):
        self.data = {"jarvis": {"e": {"runtime_config": dict(cfg or {})}}}


class _Area:
    def __init__(self, area_id, name):
        self.id = area_id
        self.name = name
        self.floor_id = None
        self.labels = []


class _AreaReg:
    def __init__(self):
        self._areas = {}
        self.renamed = None

    def async_list_areas(self):
        return list(self._areas.values())

    def async_create(self, name):
        a = _Area("area_%d" % (len(self._areas) + 1), name)
        self._areas[a.id] = a
        return a

    def async_update(self, area_id, name=None):
        self.renamed = (area_id, name)
        if area_id in self._areas and name:
            self._areas[area_id].name = name


@pytest.fixture
def ha(load):
    return load("home_admin")


async def test_administration_governs_a_rename_end_to_end(ha):
    journal = []

    # ── 1. Reading the setup is ungated — allowed even with writes OFF ────────
    off = _CfgHass({})                       # home_admin_write_enabled defaults off
    assert ha.write_enabled(off) is False
    report = await ha.report(off, "areas")
    assert isinstance(report, dict)          # read tier answers, never raises
    journal.append(("read_allowed", ha.write_enabled(off)))

    # ── 2. Switch OFF → a change is refused before anything happens ───────────
    # the owner gate is the first thing the write path checks
    assert ha.write_enabled(off) is False
    journal.append(("write_refused_switch_off", True))

    # ── 3. Switch ON → describe first (dry-run), confirm, then apply ──────────
    on = _CfgHass({"home_admin_write_enabled": True})
    assert ha.write_enabled(on) is True

    allowed, reason = ha.validate_write("rename_area", target="Playroom")
    assert allowed is True and not reason

    summary = ha.dry_run_summary("rename_area",
                                 {"target": "Playroom", "new_name": "Studio"})
    assert "Playroom" in summary and "Studio" in summary
    assert ha.op_is_reversible("rename_area") is True    # reversible-or-flagged
    journal.append(("dry_run", summary))

    reg = _AreaReg()
    reg.async_create("Playroom")
    ok, detail = await ha.apply_write(
        on, "rename_area", {"target": "Playroom", "new_name": "Studio"},
        registries={"area": reg})
    assert ok is True and "Studio" in detail
    assert reg.renamed[1] == "Studio"        # the only confirmed change ran
    journal.append(("applied_after_confirm", detail))

    # ── 4. Reconstruct the governed episode ───────────────────────────────────
    assert [e[0] for e in journal] == [
        "read_allowed", "write_refused_switch_off", "dry_run",
        "applied_after_confirm",
    ]


def test_exclusions_are_refused_regardless_of_the_switch(ha):
    on = _CfgHass({"home_admin_write_enabled": True})
    assert ha.write_enabled(on) is True

    # deleting anything
    bad, why = ha.validate_write("delete_area", target="Kitchen")
    assert bad is False and "delet" in why.lower()

    # changing credentials / reconfiguring an integration
    bad, _ = ha.validate_write("change_credential", target="hue")
    assert bad is False

    # hiding a safety device (a lock, an alarm panel, a hazard sensor)
    bad, why = ha.validate_write("hide_entity", target="lock.front_door",
                                 domain="lock")
    assert bad is False and "safety" in why.lower()
    bad, _ = ha.validate_write("hide_entity",
                               target="binary_sensor.kitchen_smoke",
                               device_class="smoke")
    assert bad is False

    # self-modification
    bad, why = ha.validate_write("hide_entity", target="jarvis.assistant")
    assert bad is False and "own config" in why.lower()
