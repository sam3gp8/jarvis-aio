"""Issue #923 — two static-audit consistency findings (no runtime repro):

1. The transient Ollama 503 ("server busy") backoff was a blocking ``time.sleep``
   duplicated in the chat and stream-open paths. It runs in an executor worker
   thread (``chat``/``chat_stream`` are dispatched via ``async_add_executor_job``),
   never on the event loop, and under the ``_OLLAMA_GATE`` concurrency cap — so it
   cannot block the loop and its worker-hold is bounded. These tests pin that the
   backoff is a single, strictly-bounded policy so it can't drift or grow unbounded.

2. ``speak`` / ``process_intent`` are declared in ``services.yaml`` but registered
   by ``proactive_audio`` rather than through ``__init__.JARVIS_SERVICE_NAMES``.
   These tests make that split a guarded invariant so neither side drifts.
"""
import ast
import inspect
import pathlib

import pytest
import yaml

COMP = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"


# ── Part 1: the Ollama 503 backoff is centralized and strictly bounded ────────

@pytest.fixture
def llm(load):
    return load("llm_provider")


def test_backoff_delay_is_capped_and_monotonic(llm):
    cap = llm.OLLAMA_BUSY_BACKOFF_CAP_S
    base = llm.OLLAMA_BUSY_BACKOFF_BASE_S
    prev = -1.0
    # Probe well past the retry ceiling — every value stays within the cap.
    for attempt in range(0, llm.OLLAMA_BUSY_MAX_RETRIES + 5):
        d = llm._ollama_backoff_delay(attempt)
        assert 0 <= d <= cap, (attempt, d)
        assert d >= prev                       # non-decreasing
        prev = d
    assert llm._ollama_backoff_delay(0) == base
    # A negative / garbage attempt never drops below base nor exceeds the cap.
    assert llm._ollama_backoff_delay(-3) == min(base, cap)


def test_total_backoff_budget_stays_small(llm):
    # Worst case: every retry 503s. The whole backoff is bounded to a couple of
    # seconds, so an executor worker is never held for minutes (the #378 class).
    total = sum(llm._ollama_backoff_delay(a) for a in range(llm.OLLAMA_BUSY_MAX_RETRIES))
    assert total <= 2.5


def test_both_retry_paths_share_the_one_backoff_helper(llm):
    # The chat round-trip and the stream-open 503 loops must both route through
    # the single helper, so the policy can't diverge between them again (#923),
    # and neither keeps an ad-hoc inline backoff formula.
    chat_src = inspect.getsource(llm._run_with_ollama_resilience)
    stream_src = inspect.getsource(llm.OllamaProvider._open_stream)
    assert "_ollama_backoff_delay(" in chat_src
    assert "_ollama_backoff_delay(" in stream_src
    assert "BACKOFF_BASE_S * (2 **" not in chat_src
    assert "BACKOFF_BASE_S * (2 **" not in stream_src


# ── Part 2: services.yaml has exactly one registration owner per service ──────

def _resolved_name_tuple(path: pathlib.Path, name: str) -> tuple:
    """Resolve a module-level ``NAME = (...)`` tuple whose elements are string
    literals or references to module-level string constants — without importing
    the module (``__init__`` and ``proactive_audio`` both pull in Home Assistant)."""
    tree = ast.parse(path.read_text())
    consts = {
        t.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        for t in node.targets if isinstance(t, ast.Name)
    }
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets):
            out = []
            for elt in node.value.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    out.append(elt.value)
                elif isinstance(elt, ast.Name) and elt.id in consts:
                    out.append(consts[elt.id])
                else:
                    raise AssertionError(f"unresolved element in {name}: {ast.dump(elt)}")
            return tuple(out)
    raise AssertionError(f"{name} not found in {path}")


def test_services_yaml_matches_exactly_one_registration_path():
    declared = set(yaml.safe_load((COMP / "services.yaml").read_text()).keys())
    jarvis_owned = set(_resolved_name_tuple(COMP / "__init__.py", "JARVIS_SERVICE_NAMES"))
    pa_owned = set(_resolved_name_tuple(COMP / "proactive_audio.py", "PROACTIVE_AUDIO_SERVICE_NAMES"))
    # No service is claimed by both registration paths…
    assert jarvis_owned.isdisjoint(pa_owned), jarvis_owned & pa_owned
    # …and together they account for exactly what services.yaml declares.
    owned = jarvis_owned | pa_owned
    assert declared == owned, {
        "declared_but_unowned": sorted(declared - owned),
        "owned_but_undeclared": sorted(owned - declared),
    }


def test_speak_and_process_intent_are_proactive_audio_owned():
    pa_owned = set(_resolved_name_tuple(COMP / "proactive_audio.py", "PROACTIVE_AUDIO_SERVICE_NAMES"))
    assert pa_owned == {"speak", "process_intent"}
    jarvis_owned = set(_resolved_name_tuple(COMP / "__init__.py", "JARVIS_SERVICE_NAMES"))
    assert "speak" not in jarvis_owned
    assert "process_intent" not in jarvis_owned
