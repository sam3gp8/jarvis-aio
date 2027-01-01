"""Guards for the conversation entity's HA dispatch contract.

HA's ConversationEntity.async_process is @final and sets up the chat session/log
before calling _async_handle_message. JARVIS must implement ONLY
_async_handle_message and must not override async_process — a shim that did
(v7.48.1) bypassed that setup on current HA and crashed voice turns with an
opaque "Unexpected error during intent recognition". These are source-level
guards because exercising the entity needs a live HA conversation stack.
"""
import inspect
import types
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "custom_components" / "jarvis" / "conversation.py"


def test_does_not_override_final_async_process():
    src = SRC.read_text()
    # No `async def async_process` method on the entity (it's @final in HA).
    assert "async def async_process(" not in src


def test_handler_is_wrapped_against_crashes():
    src = SRC.read_text()
    # The public handler HA calls delegates to an impl inside try/except, so a
    # crash surfaces with a trace instead of HA's opaque error.
    assert "async def _async_handle_message(" in src
    assert "async def _handle_message_impl(" in src
    assert "conversation handler crashed" in src


def test_handler_is_actually_a_method_of_jarvis_agent():
    """The handler MUST be a method of the registered entity class JarvisAgent.
    A stray column-0 statement once closed the class early and orphaned the whole
    handler as dead code, so HA hit its base _async_handle_message and raised
    NotImplementedError. Text-presence isn't enough — check real class membership.
    """
    import ast
    tree = ast.parse(SRC.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "JarvisAgent":
            methods = {
                n.name for n in node.body
                if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef))
            }
            assert "_async_handle_message" in methods, \
                "_async_handle_message is not a method of JarvisAgent (orphaned?)"
            assert "_handle_message_impl" in methods
            return
    raise AssertionError("JarvisAgent class not found")


def test_agentic_loop_uses_standardized_result_fields_not_raw_message():
    """Anthropic's `raw` is a Message with content blocks and no `.tool_calls` —
    building the assistant turn from `raw_message.tool_calls`/`.content` (an
    OpenAI-only shape) raised AttributeError on the first Anthropic tool turn.
    The loop must build the assistant message from the standardized
    result["text"]/result["calls"] fields instead."""
    src = SRC.read_text()
    assert "raw_message" not in src
    assert 'result["calls"]' in src


def test_context_includes_household_temperature_unit():
    """Freeform LLM output must follow Home Assistant's unit system rather than
    defaulting to Fahrenheit. The live-context builder reads the configured
    temperature unit and instructs the model to express temperatures in it, so a
    metric household hears Celsius even when JARVIS isn't quoting a sensor."""
    src = SRC.read_text()
    assert "config.units.temperature_unit" in src, \
        "conversation context must read HA's configured temperature unit"
    assert "temperatures in" in src, \
        "context must instruct the model which temperature unit to use"


import re as _re


def _load_gate_fn():
    """Exec _is_addressed_to_jarvis + its constant deps in isolation (the entity
    needs a live HA stack, so the module can't be imported wholesale)."""
    import ast, types
    src = SRC.read_text()
    tree = ast.parse(src)
    mod = types.ModuleType("conv_gate_stub")
    want_fns = {"_is_addressed_to_jarvis", "_is_stop_command"}
    want_assign = {"_COMMAND_VERBS", "_QUESTION_STARTS", "_DOMAIN_KEYWORDS",
                   "_FILLER", "_STOP_TOKENS"}
    for n in tree.body:
        seg = None
        if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in want_assign for t in n.targets):
            seg = ast.get_source_segment(src, n)
        elif isinstance(n, ast.FunctionDef) and n.name in want_fns:
            seg = ast.get_source_segment(src, n)
        if seg is not None:
            exec(compile(seg, "<conv_gate>", "exec"), mod.__dict__)
    return mod.__dict__["_is_addressed_to_jarvis"]


def test_relevance_gate_strict_drops_ambient_during_media():
    g = _load_gate_fn()
    # Real commands pass whether or not media is playing.
    for cmd in ["turn on the lights", "what's the temperature", "jarvis status", "lock the front door"]:
        assert g(cmd, strict=False) is True, cmd
        assert g(cmd, strict=True) is True, cmd
    # TV/movie dialogue fragments: still pass in a quiet room (lenient default,
    # unchanged), but are DROPPED when media is playing nearby.
    for frag in ["um sergeant", "Thank you.",
                 "than you're paid for and they're often knowing that you're"]:
        assert g(frag, strict=False) is True, frag       # lenient default unchanged
        assert g(frag, strict=True) is False, frag        # media playing → dropped


def test_multi_sentence_correction_passes_in_quiet_room_but_not_during_media():
    """A multi-sentence spoken correction with no command/question/device word
    (>=2 sentence breaks, >=8 words) is a genuine instruction, not ambient TV
    noise, in a QUIET room — the gate must pass it. The "rambling dialogue"
    drop is a TV/movie filter and only applies in strict mode (media playing).
    Regression for a correction being silently swallowed on the voice path.
    """
    g = _load_gate_fn()
    corrections = [
        "that wasn't a question. it was a correction. please look again closely",
        "no the other one. i meant the upstairs one. redo it properly for me",
    ]
    for c in corrections:
        assert g(c, strict=False) is True, c      # quiet room → heard
        assert g(c, strict=True) is False, c      # media playing → TV filter drops it


def test_gate_and_followups_are_media_aware():
    src = SRC.read_text()
    assert "_media_playing_near(device_id)" in src, "gate must check media state"
    assert "_is_addressed_to_jarvis(user_input.text, strict=" in src, "gate must pass strict"
    # The continued-conversation reopen must still be suppressed by EXTERNAL
    # media — but JARVIS's own reply speaker (the paired Cast device) is excluded
    # so it never suppresses the very reopen it's deciding.
    assert "self._media_playing_near(\n                    reopen_device, exclude=reopen_speaker)" in src, \
        "reopen's media check must exclude the reply speaker"
    m = _re.search(r"def _media_playing_near\(.*?\n(.*?)\n\n    def ", src, _re.S)
    assert m and "movie_media_player" in m.group(1) and "entity_area" in m.group(1), \
        "media detector must check the movie player + the satellite's area"
    assert "exclude" in m.group(1), "media detector must honour an exclude set"


def test_reopen_uses_should_reopen_and_grace():
    """The reopen decision must use should_reopen (question/offer OR opt-in
    follow-up mode), and an expected follow-up must relax the strict gate once."""
    src = SRC.read_text()
    assert "_cc.should_reopen(response_text)" in src, \
        "reopen must use should_reopen, not only should_continue"
    assert "_ccg.consume_followup(device_id)" in src, \
        "the strict gate must consult the follow-up grace window"
    # The satellite-plays branch must grace the follow-up on the TURN's own
    # device: reopen_device is None when the reply streamed or the satellite spoke
    # it itself, and note_followup_expected(None) is a silent no-op.
    assert "_reopen_dev = reopen_device or device_id" in src, \
        "the satellite-plays branch must fall back to the turn device, not None"
    assert "_cc.note_followup_expected(_reopen_dev)" in src, \
        "the satellite-plays branch must grace the follow-up on the real device"


def test_stop_command_bargein_passes_strict_gate():
    """#717: a stop/cancel/be-quiet command must beat the strict ambient gate no
    matter where the stop word sits or which language — "MUSIK STOP!" shouted over
    a playing speaker was being dropped because the first-word verb check missed a
    stop word that wasn't first."""
    g = _load_gate_fn()
    # The reported failure and its kin: stop word NOT first, under strict (media).
    for cmd in ["musik stop", "music stop", "please stop", "ok jarvis stop",
                "be quiet", "musik aus stopp", "media stop"]:
        assert g(cmd, strict=True) is True, cmd
    # Other-language stop words, any position, strict.
    for cmd in ["stopp", "arrête", "basta", "silencio", "zitto", "ruhe"]:
        assert g(cmd, strict=True) is True, cmd
    # A bare first-word stop already passed, but confirm it still does.
    assert g("stop", strict=True) is True
    # Guard the bound: a long ambient/TV sentence that merely contains "stop" is
    # NOT force-passed by the stop path (it has no other signal → dropped strict).
    assert g("and then he said he just would not stop talking about it", strict=True) is False


def test_gate_goes_strict_in_quiet_hours():
    """At night, ambient/TV speech a satellite transcribes must be dropped, not
    answered aloud (and cast to a speaker). The gate must tighten to strict when
    quiet hours are active, not only when media is detected playing nearby."""
    src = SRC.read_text()
    assert "_quiet = self._in_quiet_hours()" in src, "gate must check quiet hours"
    assert "_strict_gate = _media_near or _quiet" in src, \
        "gate must be strict when media is playing OR during quiet hours"
    assert "_is_addressed_to_jarvis(user_input.text, strict=_strict_gate)" in src


def test_quiet_hours_helper_uses_observer_window():
    """_in_quiet_hours reads the configured observer quiet window and delegates to
    the shared crossing-midnight check."""
    src = SRC.read_text()
    m = _re.search(r"def _in_quiet_hours\(self\).*?\n(.*?)\n\n    def ", src, _re.S)
    assert m, "_in_quiet_hours method must exist on the agent"
    body = m.group(1)
    assert "observer_quiet_start" in body and "observer_quiet_end" in body
    assert "sleep_detection._in_quiet_hours" in body


def test_media_detector_treats_tv_on_as_playing():
    """A Samsung/LG-style TV reports 'on' while showing content and only 'playing'
    while casting — so the owner's designated movie player being ON must tighten
    the ambient gate too, not just a literal 'playing' state."""
    src = SRC.read_text()
    m = _re.search(r"def _media_playing_near\(.*?\n(.*?)\n\n    def ", src, _re.S)
    body = m.group(1)
    # the movie-player branch accepts on/playing/buffering
    assert _re.search(r'"playing",\s*"buffering",\s*"on"', body), \
        "movie player 'on' must count as media playing"


def test_reported_tv_lines_dropped_in_strict():
    """The exact ambient lines JARVIS answered at night in the field (TV/movie
    audio a satellite transcribed) must be dropped once the gate is strict — which
    now happens during quiet hours — while a real command still passes."""
    g = _load_gate_fn()
    tv_noise = [
        "Thank you for watching.", "Thank you.", "Guys, guys, guys.",
        "That's it!", "1,000", "I don't think so.",
        "No, no. Detroit. We're talking about Detroit.",
        "we could make that girl not a younger generation",
    ]
    for line in tv_noise:
        assert g(line, strict=True) is False, line      # strict (quiet hours/TV) → dropped
    # A genuine late-night command is still heard in strict mode.
    for cmd in ["turn off the lights", "what time is it", "jarvis goodnight"]:
        assert g(cmd, strict=True) is True, cmd


def test_gate_passes_non_english_requests_in_strict_mode():
    """#865: during quiet hours (strict) a legitimate request/question in a
    supported non-English language must still pass — only genuinely ambient
    speech is dropped. Field report (German locale): briefing requests were
    swallowed at night because the strict gate's positive-signal sets covered
    English (and #554's device-control verbs) but NOT request/info imperatives
    like "gib"/"ignoriere", question words, or device nouns in other languages.
    """
    g = _load_gate_fn()
    passes = [
        # the exact reported German inputs (imperatives "gib" / "ignoriere")
        "Gib mir bitte einen Briefing über den Zustand des Hauses.",
        "Ignoriere die Uhrzeit und gib mir einen Briefing über den Zustand",
        # other common German request/info imperatives
        "Sag mir den Status des Hauses",
        "Zeig mir die Kameras",
        "Erinnere mich an die Heizung",
        # German questions
        "Wie ist der Zustand des Hauses?",
        "Was ist die Temperatur im Wohnzimmer?",
        "Welche Lichter sind an?",
        # German device noun anywhere in the utterance (no leading command verb)
        "das Licht im Flur bitte",
        # parity: French / Spanish / Italian requests and questions
        "Dis-moi l'état de la maison",
        "Quel est l'état de la maison",
        "Dame un informe de la casa",
        "Cuál es la temperatura",
        "Dimmi lo stato della casa",
        "Qual è la temperatura",
    ]
    for s in passes:
        assert g(s, strict=True) is True, s
    # Ambient German TV-style filler with no request/question/device signal is
    # still dropped in strict mode (the quiet-hours protection must survive).
    for noise in ["Und dann sagte er einfach nichts mehr dazu.", "Also gut.",
                  "Ja genau, das meinte ich ja auch."]:
        assert g(noise, strict=True) is False, noise


def _load_conversation_module(monkeypatch):
    """Import the real conversation module under minimal HA stubs so the saved
    file's runtime logic is exercised instead of only checking source text."""
    import importlib.util
    import sys
    import types

    pkg_name = "jarvis_cov_stub"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(SRC.parent)]
    monkeypatch.setitem(sys.modules, pkg_name, pkg)

    if "homeassistant" not in sys.modules:
        ha = types.ModuleType("homeassistant")
        core = types.ModuleType("homeassistant.core")
        core.HomeAssistant = type("HomeAssistant", (), {})
        sys.modules["homeassistant"] = ha
        sys.modules["homeassistant.core"] = core
        ha.core = core

    helpers = sys.modules.setdefault("homeassistant.helpers", types.ModuleType("homeassistant.helpers"))
    intent_mod = types.ModuleType("homeassistant.helpers.intent")
    llm_mod = types.ModuleType("homeassistant.helpers.llm")
    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")
    ep_mod = types.ModuleType("homeassistant.helpers.entity_platform")
    cfg_mod = types.ModuleType("homeassistant.config_entries")

    class IntentResponse:
        def __init__(self, language=None):
            self.language = language
            self.speech = ""

        def async_set_speech(self, speech):
            self.speech = speech

    class LLMContext:
        def __init__(self, platform=None, context=None, user_prompt=None, language=None,
                     assistant=None, device_id=None):
            self.platform = platform
            self.context = context
            self.user_prompt = user_prompt
            self.language = language
            self.assistant = assistant
            self.device_id = device_id

    class ToolInput:
        def __init__(self, tool_name=None, tool_args=None, platform=None, context=None,
                     user_prompt=None, language=None, assistant=None, device_id=None):
            self.tool_name = tool_name
            self.tool_args = tool_args
            self.platform = platform
            self.context = context
            self.user_prompt = user_prompt
            self.language = language
            self.assistant = assistant
            self.device_id = device_id

    class DeviceInfo:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class ConfigEntry:
        def __init__(self, entry_id="test-entry"):
            self.entry_id = entry_id

    class ConversationEntityFeature:
        CONTROL = "control"

    class ConversationEntity:
        pass

    class ConversationInput:
        def __init__(self, text="", device_id=None, conversation_id="cid", language="en"):
            self.text = text
            self.device_id = device_id
            self.conversation_id = conversation_id
            self.language = language
            self.context = {}

    class ConversationResult:
        def __init__(self, response=None, conversation_id=None):
            self.response = response
            self.conversation_id = conversation_id
            self.continue_conversation = False

    intent_mod.IntentResponse = IntentResponse
    llm_mod.LLMContext = LLMContext
    llm_mod.ToolInput = ToolInput
    llm_mod.async_get_api = lambda *a, **k: None
    dr_mod.DeviceInfo = DeviceInfo
    ep_mod.AddEntitiesCallback = object
    cfg_mod.ConfigEntry = ConfigEntry

    components = types.ModuleType("homeassistant.components")
    conv_mod = types.ModuleType("homeassistant.components.conversation")
    conv_mod.ConversationEntity = ConversationEntity
    conv_mod.ConversationEntityFeature = ConversationEntityFeature
    conv_mod.ConversationInput = ConversationInput
    conv_mod.ConversationResult = ConversationResult
    conv_mod.HOME_ASSISTANT_AGENT = "home_assistant"

    monkeypatch.setitem(sys.modules, "homeassistant.helpers", helpers)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.intent", intent_mod)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.llm", llm_mod)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.device_registry", dr_mod)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.entity_platform", ep_mod)
    monkeypatch.setitem(sys.modules, "homeassistant.config_entries", cfg_mod)
    monkeypatch.setitem(sys.modules, "homeassistant.components", components)
    monkeypatch.setitem(sys.modules, "homeassistant.components.conversation", conv_mod)
    components.conversation = conv_mod
    helpers.intent = intent_mod
    helpers.llm = llm_mod
    helpers.device_registry = dr_mod
    helpers.entity_platform = ep_mod

    const_mod = types.ModuleType(f"{pkg_name}.const")
    directive_presets = {"guardian_steward": "Directive text"}
    for name, value in {
        "DOMAIN": "jarvis",
        "CONF_BROADCAST_SPEAKERS": "broadcast_speakers",
        "CONF_CAST_ANNOUNCE": "cast_announce",
        "CONF_CAST_SPEAKERS": "cast_speakers",
        "CONF_DIRECTIVE": "directive",
        "CONF_DIRECTIVE_PRESET": "directive_preset",
        "CONF_HONORIFIC": "honorific",
        "CONF_MODEL": "model",
        "CONF_REPLY_SPEAKERS": "reply_speakers",
        "CONF_ROOM_ROUTING": "room_routing",
        "CONF_TTS_ENGINE": "tts_engine",
        "CONF_USE_HASS_API": "use_hass_api",
        "CONF_EXTRA_LLM_APIS": "extra_llm_apis",
        "CONF_VOICE_SATELLITES": "voice_satellites",
        "DEFAULT_DIRECTIVE_PRESET": "guardian_steward",
        "DEFAULT_HONORIFIC": "sir",
        "DEFAULT_MODEL": "openai/gpt-oss-120b",
        "DEFAULT_ROOM_ROUTING": True,
        "DEFAULT_TTS_ENGINE": "auto",
        "JARVIS_PERSONA": "You are JARVIS.",
        "ALL_SPEAKERS_VALUE": "__all__",
    }.items():
        setattr(const_mod, name, value)

    def get_directive(preset_name: str = "guardian_steward", custom_directive: str = "") -> str:
        custom = (custom_directive or "").strip()
        if custom:
            return custom
        return directive_presets.get(preset_name, directive_presets["guardian_steward"])

    const_mod.get_directive = get_directive
    const_mod.resolve_provider_base_url = lambda config, provider: (
        config.get("custom_base_url") or config.get("ollama_base_url")
        or config.get("llm_base_url")
    )
    monkeypatch.setitem(sys.modules, f"{pkg_name}.const", const_mod)

    def _setter(name, mod):
        monkeypatch.setitem(sys.modules, f"{pkg_name}.{name}", mod)

    audio_routing = types.ModuleType(f"{pkg_name}.audio_routing")
    audio_routing.reply_targets = lambda *a, **k: ["media_player.living_room"]
    audio_routing.reply_target = lambda *a, **k: None
    audio_routing.entity_area = lambda hass, entity_id: "living_room" if entity_id else None
    audio_routing._entities_by_domain = lambda hass, domain: ["media_player.tv"]
    _setter("audio_routing", audio_routing)

    database_mod = types.ModuleType(f"{pkg_name}.database")
    database_mod.save_message = lambda *a, **k: None
    _setter("database", database_mod)

    llm_provider = types.ModuleType(f"{pkg_name}.llm_provider")
    llm_provider.create_provider = lambda *a, **k: object()
    _setter("llm_provider", llm_provider)

    presence_mod = types.ModuleType(f"{pkg_name}.presence")
    presence_mod.presence_context_string = lambda hass: "Sam is home."
    _setter("presence", presence_mod)

    tts_mod = types.ModuleType(f"{pkg_name}.tts_helper")
    tts_mod.resolve_tts_entity = lambda hass, configured: "tts.piper"
    tts_mod.async_announce = lambda *a, **k: None
    tts_mod.reply_tts_for_language = (
        lambda hass, configured, language, agent_id=None: ("tts.piper", None, None))
    _setter("tts_helper", tts_mod)

    paths_mod = types.ModuleType(f"{pkg_name}.paths")
    paths_mod.config_path_str = lambda name: str(SRC.parent / name)
    _setter("paths", paths_mod)

    spy_mod = types.ModuleType(f"{pkg_name}.recognition")
    spy_mod.recognition_context_string = lambda hass: "Recognition: Sam"
    _setter("recognition", spy_mod)

    async def try_local(hass, text, honorific, force=False, lang=None, device_id=None):
        return types.SimpleNamespace(handled=True, text=f"Handled: {text}")

    local_engine = types.ModuleType(f"{pkg_name}.local_engine")
    local_engine.try_local = try_local
    local_engine.score_complexity = lambda text: 0
    _setter("local_engine", local_engine)

    memory_thread = types.ModuleType(f"{pkg_name}.memory_thread")
    memory_thread.config = lambda: (False, 0, 0)
    memory_thread.load_recent = lambda *a, **k: []
    _setter("memory_thread", memory_thread)

    memory_mod = types.ModuleType(f"{pkg_name}.memory")
    memory_mod.store_memory = lambda *a, **k: None
    memory_mod.get_conversation_context = lambda *a, **k: None
    _setter("memory", memory_mod)

    knowledge_mod = types.ModuleType(f"{pkg_name}.knowledge")
    knowledge_mod.prompt_block = lambda *a, **k: ""
    _setter("knowledge", knowledge_mod)

    identity_mod = types.ModuleType(f"{pkg_name}.identity")
    identity_mod.resolve = lambda *a, **k: types.SimpleNamespace(person="Sam")
    identity_mod.subject_for = lambda ident: "person:Sam"
    _setter("identity", identity_mod)

    cognitive_core = types.ModuleType(f"{pkg_name}.cognitive_core")
    cognitive_core.get_pending_offer = lambda: None
    cognitive_core.log_command = lambda *a, **k: None
    _setter("cognitive_core", cognitive_core)

    connectivity = types.ModuleType(f"{pkg_name}.connectivity")
    connectivity.allow_request = lambda: True
    connectivity.record_success = lambda: None
    connectivity.record_failure = lambda: None
    _setter("connectivity", connectivity)

    ha_secrets = types.ModuleType(f"{pkg_name}.ha_secrets")
    async def get_provider_key(hass, provider):
        return f"key-for-{provider}"
    ha_secrets.async_get_provider_key = get_provider_key
    _setter("ha_secrets", ha_secrets)

    jarvis_config = types.ModuleType(f"{pkg_name}.jarvis_config")
    jarvis_config.runtime_get = lambda hass, entry, key, default=None: default
    jarvis_config.effective_config = lambda entry: {
        "custom_base_url": "https://persisted.example",
        "keep": "persisted",
        "empty": "persisted",
    }
    _setter("jarvis_config", jarvis_config)

    agent_mod = types.ModuleType(f"{pkg_name}.agent")
    async def run_agent(*args, **kwargs):
        return "A concise answer."
    agent_mod.run_agent = run_agent
    _setter("agent", agent_mod)

    continued = types.ModuleType(f"{pkg_name}.continued_conversation")
    continued.enabled = lambda: False
    continued.should_continue = lambda text: False
    continued.satellite_for_device = lambda hass, device_id: None
    continued.speaker_reopen_enabled = lambda: False
    continued.schedule_reopen = lambda *a, **k: None
    _setter("continued_conversation", continued)

    websocket = types.ModuleType(f"{pkg_name}.websocket")
    websocket.jarvis_log = lambda *a, **k: None
    _setter("websocket", websocket)

    voice_recognition = types.ModuleType(f"{pkg_name}.voice_recognition")
    voice_recognition.maybe_fire_enrollment = lambda *a, **k: None
    _setter("voice_recognition", voice_recognition)

    if f"{pkg_name}.conversation" in sys.modules:
        del sys.modules[f"{pkg_name}.conversation"]

    spec = importlib.util.spec_from_file_location(f"{pkg_name}.conversation", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"{pkg_name}.conversation"] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_dispatch_agent(mod):
    class FakeHass:
        def __init__(self):
            self.data = {}
            self.config = types.SimpleNamespace(
                units=types.SimpleNamespace(temperature_unit="C"))
            self.states = types.SimpleNamespace(
                async_all=lambda domain: [],
                get=lambda entity_id: types.SimpleNamespace(state="idle"),
            )
            self.created_tasks = []

        async def async_add_executor_job(self, func, *args):
            return func(*args)

        def async_create_task(self, task):
            self.created_tasks.append(task)

    agent = object.__new__(mod.JarvisAgent)
    agent.hass = FakeHass()
    agent.entry = types.SimpleNamespace(entry_id="entry-1")
    agent._client = object()
    agent._histories = {}
    agent._threaded = set()
    agent._fallback_idx = 0
    agent._opt = lambda key, default=None: default
    agent._rt_opt = lambda key, default=None: default
    agent._honorific = lambda: "sir"
    agent._use_hass_api = lambda: False
    agent._media_playing_near = lambda device_id: False
    return agent


def test_real_runtime_helpers_execute_dedup_and_gate_branches(monkeypatch):
    mod = _load_conversation_module(monkeypatch)

    assert mod._dedup_key("Turn on the lights!") == "turn on the lights"
    assert mod._check_and_claim_dedup("Turn on the lights", "device-1") == (False, None)
    assert mod._check_and_claim_dedup("Turn on the lights", "device-2") == (True, None)
    mod._record_dedup_response("Turn on the lights", "done sir")
    assert mod._check_and_claim_dedup("Turn on the lights", "device-3") == (True, "done sir")

    assert mod._is_addressed_to_jarvis("turn on the lights") is True
    assert mod._is_addressed_to_jarvis("um, so you know", strict=True) is False
    assert mod._is_addressed_to_jarvis("what is the weather", strict=False) is True
    assert mod._is_connectivity_failure("Reasoning systems are connecting to the model") is True
    assert mod._is_connectivity_failure("Reasoning systems are stable") is False

    assert mod._ha_kwargs(type("X", (), {"__init__": lambda self, *, a, b, **kwargs: None}),
                          a=1, b=2, c=3) == {"a": 1, "b": 2}
    assert mod._ha_kwargs(type("Y", (), {"__init__": lambda self, *, a, **kwargs: None}),
                          a=1, c=3) == {"a": 1}


def test_agent_media_detector_executes_real_state_logic(monkeypatch):
    import sys

    mod = _load_conversation_module(monkeypatch)

    class FakeState:
        def __init__(self, state):
            self.state = state

    class FakeHass:
        def __init__(self):
            self.data = {}
            self.config = types.SimpleNamespace(units=types.SimpleNamespace(temperature_unit="C"))
            self.states = types.SimpleNamespace(
                get=lambda entity_id: {"media_player.movie": FakeState("playing")} .get(entity_id),
                async_all=lambda domain: [FakeState("playing")] if domain == "media_player" else [],
            )

    fake_hass = FakeHass()
    agent = object.__new__(mod.JarvisAgent)
    agent.hass = fake_hass
    agent.entry = types.SimpleNamespace(entry_id="entry-1")
    agent._rt_opt = lambda key, default=None: "media_player.movie" if key == "movie_media_player" else default

    assert agent._media_playing_near("device-1") is True

    fake_hass.states.get = lambda entity_id: {
        "media_player.tv": FakeState("playing")}.get(entity_id)
    agent._rt_opt = lambda key, default=None: default
    sys.modules[f"{mod.__package__}.continued_conversation"].satellite_for_device = (
        lambda hass, device_id: "assist_satellite.room")
    sys.modules[f"{mod.__package__}.audio_routing"].entity_area = (
        lambda hass, entity_id: "living_room")
    assert agent._media_playing_near("device-1") is True


def test_persona_cache_read_and_refresh_run_in_executor_flow(monkeypatch, tmp_path):
    mod = _load_conversation_module(monkeypatch)
    file_path = tmp_path / "jarvis_persona.txt"
    file_path.write_text("I am JARVIS.")
    mod.PERSONA_FILE = str(file_path)
    mod._persona_cache.update({"mtime": 0.0, "text": None, "checked": 0.0})

    mtime, text = mod._sync_load_persona()
    assert text == "I am JARVIS."
    assert mtime > 0

    class FakeHass:
        async def async_add_executor_job(self, func, *args):
            return func(*args)

    async def _run():
        await mod._ensure_persona_loaded(FakeHass())

    import asyncio
    asyncio.run(_run())
    assert mod._persona_cache["text"] == "I am JARVIS."


def test_handle_message_local_success_builds_response_and_history(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)

    user_input = types.SimpleNamespace(
        text="turn on the lights",
        device_id=None,
        conversation_id="conversation-1",
        language="en",
        context={},
    )
    result = asyncio.run(agent._handle_message_impl(user_input))

    assert result.conversation_id == "conversation-1"
    assert result.response.speech == "Handled: turn on the lights"
    assert agent._histories["conversation-1"] == [
        {"role": "user", "content": "turn on the lights"},
        {"role": "assistant", "content": "Handled: turn on the lights"},
    ]


def test_agent_constructor_and_config_helpers_use_shared_client(monkeypatch):
    mod = _load_conversation_module(monkeypatch)
    client = types.SimpleNamespace(name="test-provider")
    hass = types.SimpleNamespace(data={"jarvis": {"entry-1": {"client": client}}})
    entry = types.SimpleNamespace(entry_id="entry-1")

    agent = mod.JarvisAgent(hass, entry)

    assert agent._client is client
    assert agent._attr_unique_id == "entry-1"
    assert agent._model() == "openai/gpt-oss-120b"
    assert agent._honorific() == "sir"
    assert agent._use_hass_api() is True


def test_speaker_helpers_parse_fallbacks_and_runtime_pairings(monkeypatch):
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    options = {
        "announcement_speakers": '["assist_satellite.mic", "media_player.den"]',
        "voice_satellites": ["assist_satellite.mic"],
        "reply_speakers": ["media_player.den"],
        "broadcast_speakers": [],
        "cast_speakers": [],
        "room_routing": True,
    }
    agent._opt = lambda key, default=None: options.get(key, default)
    agent.hass.data = {"jarvis": {"entry-1": {
        "runtime_config": {"satellite_pairings": '{"sat-1": "media_player.den"}'},
    }}}
    routed = {}

    def reply_targets(hass, **kwargs):
        routed.update(kwargs)
        return ["media_player.den"]

    mod.reply_targets = reply_targets

    assert agent._broadcast_fallback_speakers() == ["media_player.den"]
    assert agent._speakers("sat-1") == ["media_player.den"]
    assert routed["satellite_pairings"] == {"sat-1": "media_player.den"}
    assert routed["room_routing"] is True


def test_handle_message_routes_reply_to_configured_speaker(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    user_input = types.SimpleNamespace(
        text="turn on the lights", device_id="sat-1",
        conversation_id="routed", language="en", context={})

    result = asyncio.run(agent._handle_message_impl(user_input))

    assert result.response.speech == ""
    assert result.conversation_id == "routed"
    assert len(agent.hass.created_tasks) == 1


def test_history_is_bounded_and_cross_session_seeded_once(monkeypatch):
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    agent._histories["long"] = [
        {"role": "user", "content": str(index)} for index in range(25)]

    bounded = agent._history("long")
    assert len(bounded) == mod.MAX_HISTORY
    assert bounded[0]["content"] == "5"

    memory_thread = sys.modules[f"{mod.__package__}.memory_thread"]
    calls = []
    memory_thread.config = lambda: (True, 24, 5)

    async def load_recent(hass, hours, limit):
        calls.append((hours, limit))
        return [{"role": "assistant", "content": "Earlier context"}]

    memory_thread.load_recent = load_recent
    history = []

    async def seed_twice():
        await agent._maybe_seed_history("fresh", history)
        await agent._maybe_seed_history("fresh", history)

    asyncio.run(seed_twice())

    assert history == [{"role": "assistant", "content": "Earlier context"}]
    assert calls == [(24, 5)]


def test_get_hass_api_returns_api_or_degrades_to_chat_only(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    user_input = types.SimpleNamespace(
        context={}, text="turn on the lights", language="en", device_id="sat-1")
    api = types.SimpleNamespace(tools=[])

    async def get_api(hass, domain, context):
        assert domain == "assist"
        assert context.user_prompt == user_input.text
        return api

    mod.llm.async_get_api = get_api
    assert asyncio.run(agent._get_hass_api(user_input)) is api

    async def fail_api(*args):
        raise RuntimeError("Assist API unavailable")

    mod.llm.async_get_api = fail_api
    assert asyncio.run(agent._get_hass_api(user_input)) is None


def test_agentic_loop_executes_tool_and_returns_followup_text(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)

    class FakeClient:
        def __init__(self):
            self.results = [
                {"tool_calls": [{"id": "call-1", "name": "turn_on",
                                 "args": {"entity_id": "light.study"}}], "text": ""},
                {"tool_calls": [], "text": "The study light is on."},
            ]

        def chat(self, **kwargs):
            return self.results.pop(0)

    class FakeApi:
        tools = [types.SimpleNamespace(
            name="turn_on", description="Turn on an entity", parameters={})]

        async def async_call_tool(self, tool_input):
            assert tool_input.tool_name == "turn_on"
            assert tool_input.tool_args == {"entity_id": "light.study"}
            return {"success": True}

    agent._client = FakeClient()
    user_input = types.SimpleNamespace(
        text="turn on the study light", language="en", device_id=None, context={})
    result = asyncio.run(agent._agentic_loop(
        [{"role": "user", "content": user_input.text}], "persona", FakeApi(), user_input))

    assert result == "The study light is on."
    assert agent._client.results == []


def test_agentic_loop_uses_plain_chat_without_tools(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)

    class FakeClient:
        def chat(self, **kwargs):
            assert kwargs["messages"][0] == {"role": "system", "content": "persona"}
            assert "tools" not in kwargs
            return {"text": "A plain response."}

    agent._client = FakeClient()
    result = asyncio.run(agent._agentic_loop(
        [{"role": "user", "content": "hello"}], "persona", None,
        types.SimpleNamespace()))

    assert result == "A plain response."


def test_async_setup_entry_uses_shared_or_deferred_provider(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    entry = types.SimpleNamespace(entry_id="entry-1")
    shared_client = object()

    class FakeHass:
        def __init__(self, data):
            self.data = data

        async def async_add_executor_job(self, func, *args):
            return func(*args)

    async def setup(data):
        hass = FakeHass(data)
        added = []
        await mod.async_setup_entry(hass, entry, added.extend)
        return added

    shared = asyncio.run(setup({"jarvis": {"entry-1": {"client": shared_client}}}))
    assert len(shared) == 1
    assert shared[0]._client is shared_client

    created = object()
    provider_calls = []

    def create_provider(*args):
        provider_calls.append(args)
        return created

    mod.create_provider = create_provider
    deferred = asyncio.run(setup({}))
    assert len(deferred) == 1
    assert deferred[0]._client is created
    assert provider_calls == [(
        "groq", "key-for-groq", "openai/gpt-oss-120b", "https://persisted.example")]


def test_handle_message_silences_duplicate_and_ambient_turns(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    mod._check_and_claim_dedup("turn on the lights", "winner")
    duplicate = types.SimpleNamespace(
        text="turn on the lights", device_id="other", conversation_id="dup",
        language="en", context={})
    duplicate_result = asyncio.run(agent._handle_message_impl(duplicate))
    assert duplicate_result.response.speech == ""
    assert duplicate_result.conversation_id == "dup"

    # Ambient filler is silenced ONLY on a voice turn (device_id present) — that
    # is the only path a satellite can transcribe TV/background speech onto.
    ambient = types.SimpleNamespace(
        text="um so", device_id="sat-voice",
        conversation_id="ambient", language="en", context={})
    ambient_result = asyncio.run(agent._handle_message_impl(ambient))
    assert ambient_result.response.speech == ""
    assert ambient_result.conversation_id == "ambient"


def test_typed_panel_input_is_never_relevance_gated(monkeypatch):
    """A typed panel / text-Assist message (no device_id) must never be dropped
    by the relevance gate. The gate is an ambient-voice backstop; typed input
    carries no ambient noise and is always addressed to JARVIS. Regression for
    the reported "(JARVIS returned no text.)" bug: a multi-sentence typed
    correction tripped the gate's "rambling dialogue" heuristic (>=2 sentence
    breaks, >=8 words, no command/question/device word) and returned empty
    speech. It must now reach the engine and get a real reply.
    """
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    correction = ("that wasn't a question. it was a correction. "
                  "Please view previous again closely")
    # Sanity: the raw gate heuristic WOULD reject this as ambient on a voice
    # turn with media playing (strict). Typed input must bypass the gate anyway.
    assert mod._is_addressed_to_jarvis(correction, strict=True) is False
    typed = types.SimpleNamespace(
        text=correction, device_id=None, conversation_id="typed",
        language="en", context={})
    result = asyncio.run(agent._handle_message_impl(typed))
    # Not gated → local engine handled it → non-empty reply (not the empty
    # speech the frontend renders as "(JARVIS returned no text.)").
    assert result.response.speech == f"Handled: {correction}"
    assert result.response.speech != ""
    assert result.conversation_id == "typed"


def test_public_handler_converts_unexpected_exception_to_spoken_error(monkeypatch):
    import asyncio

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)

    async def fail_impl(user_input, chat_log=None):
        raise RuntimeError("unexpected failure")

    agent._handle_message_impl = fail_impl
    user_input = types.SimpleNamespace(
        text="hello", device_id=None, conversation_id="crashed",
        language="en", context={})

    result = asyncio.run(agent._async_handle_message(user_input))

    assert result.conversation_id == "crashed"
    assert result.response.speech == "I ran into an internal error handling that request."


def test_handle_message_uses_offline_response_when_local_salvage_fails(monkeypatch):
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    connectivity = sys.modules[f"{mod.__package__}.connectivity"]
    calls = []

    async def unhandled_local(hass, text, honorific, force=False, lang=None, device_id=None):
        calls.append(force)
        return types.SimpleNamespace(handled=False, text="")

    local_engine.try_local = unhandled_local
    connectivity.allow_request = lambda: False
    user_input = types.SimpleNamespace(
        text="explain the history of the Roman empire", device_id=None,
        conversation_id="offline", language="en", context={})

    result = asyncio.run(agent._handle_message_impl(user_input))

    assert calls == [False, True]
    assert "offline at the moment" in result.response.speech
    assert result.conversation_id == "offline"


def test_handle_message_escalates_with_merged_runtime_config(monkeypatch):
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    runtime_config = {
        "custom_base_url": "https://live.example",
        "keep": "live",
        "empty": "",
    }
    agent.hass.data = {"jarvis": {"entry-1": {"runtime_config": runtime_config}}}
    options = {
        "llm_provider": "custom",
        "model": "live-model",
        "custom_base_url": "https://live.example",
        "ollama_base_url": "",
        "llm_base_url": "",
    }
    agent._rt_opt = lambda key, default=None: options.get(key, default)
    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    async def unhandled_local(*args, **kwargs):
        return types.SimpleNamespace(handled=False, text="")
    local_engine.try_local = unhandled_local

    calls = []
    agent_mod = sys.modules[f"{mod.__package__}.agent"]
    async def capture_agent(hass, **kwargs):
        calls.append(kwargs)
        return "A concise answer."
    agent_mod.run_agent = capture_agent
    user_input = types.SimpleNamespace(
        text="what is the history of the Roman empire", device_id=None,
        conversation_id="escalated", language="en", context={})

    result = asyncio.run(agent._handle_message_impl(user_input))

    assert result.response.speech == "A concise answer."
    assert calls[0]["provider_name"] == "custom"
    assert calls[0]["api_key"] == "key-for-custom"
    assert calls[0]["model"] == "live-model"
    assert calls[0]["base_url"] == "https://live.example"
    assert calls[0]["config"] == {
        "custom_base_url": "https://live.example",
        "keep": "live",
        "empty": "persisted",
    }


def test_streamed_reply_still_carries_full_text_as_speech(monkeypatch):
    """Regression: a reply that streams into HA's chat log must STILL set the
    whole answer as the IntentResponse speech. HA's own streaming agents do this
    — the voice pipeline plays the stream once, while the Assist text chat, the
    logbook, and any pipeline that doesn't consume the delta stream for TTS read
    the result's speech. Blanking it when streamed made every text-chat turn come
    back empty (the "blank reply" the owner saw for a chat request)."""
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    # Owner has turned streaming_reply on (merged from live panel runtime_config).
    agent.hass.data = {"jarvis": {"entry-1": {
        "runtime_config": {"streaming_reply": True}}}}

    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    async def unhandled_local(*args, **kwargs):
        return types.SimpleNamespace(handled=False, text="")
    local_engine.try_local = unhandled_local

    # A chat log that exposes HA's 2025.7+ delta-stream API and drains it, so the
    # bridge reports it actually streamed (spoke=True → streamed_to_chat_log).
    streamed_chunks = []

    class _ChatLog:
        async def async_add_delta_content_stream(self, agent_id, stream):
            async for d in stream:
                if "content" in d:
                    streamed_chunks.append(d["content"])

    # run_agent streams its answer through on_text_delta (as the real agent does
    # when the provider streams), then returns the whole answer.
    full = "I can place calls, sir. Shall I ring that number now?"
    agent_mod = sys.modules[f"{mod.__package__}.agent"]
    async def streaming_agent(hass, **kwargs):
        on_delta = kwargs.get("on_text_delta")
        assert on_delta is not None, "streaming turn must pass on_text_delta"
        for part in ("I can place calls, sir. ", "Shall I ring that number now?"):
            on_delta(part)
        return full
    agent_mod.run_agent = streaming_agent

    user_input = types.SimpleNamespace(
        text="are you able to place calls, and how?", device_id=None,
        conversation_id="chat", language="en", context={})

    result = asyncio.run(agent._handle_message_impl(user_input, _ChatLog()))

    # It really streamed into the chat log …
    assert streamed_chunks == ["I can place calls, sir. ",
                               "Shall I ring that number now?"]
    # … and the canonical reply is the full answer, NOT an empty string.
    assert result.response.speech == full
    assert result.response.speech != ""
    assert result.conversation_id == "chat"


def test_streamed_voice_followup_grace_uses_the_turn_device(monkeypatch):
    """Regression: when a VOICE reply streams into the chat log (streaming_reply
    on) — or the satellite simply speaks the reply itself — the Cast-routing
    block is skipped, so ``reopen_device`` stays None. The continued-conversation
    follow-up grace must still be recorded for THIS turn's own satellite device,
    not None. ``note_followup_expected(None)`` is a silent no-op, so the grace was
    never recorded: JARVIS asked a follow-up question, reopened the mic, and then
    the owner's answer was dropped by the strict quiet-hours/media gate — the "no
    response in conversation" the owner saw with streaming_reply on."""
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    # barge_in off (default); relevance_gate on; it is quiet hours, so the gate is
    # STRICT — exactly the condition under which a missing grace drops the answer.
    agent._opt = lambda key, default=None: {
        "barge_in": False, "relevance_gate": True}.get(key, default)
    agent._in_quiet_hours = lambda: True
    # The continue block's media check passes an ``exclude`` kwarg.
    agent._media_playing_near = lambda device_id, exclude=None: False
    # Owner has streaming_reply on (so the Cast block is skipped → reopen_device None).
    agent.hass.data = {"jarvis": {"entry-1": {
        "runtime_config": {"streaming_reply": True}}}}

    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    async def unhandled_local(*args, **kwargs):
        return types.SimpleNamespace(handled=False, text="")
    local_engine.try_local = unhandled_local

    cc = sys.modules[f"{mod.__package__}.continued_conversation"]
    noted = []
    cc.enabled = lambda: True
    cc.should_reopen = lambda text: text.strip().endswith("?")
    cc.consume_followup = lambda device_id: False
    cc.note_followup_expected = lambda device_id, ttl=12.0: noted.append(device_id)

    class _ChatLog:
        async def async_add_delta_content_stream(self, agent_id, stream):
            async for _ in stream:
                pass

    agent_mod = sys.modules[f"{mod.__package__}.agent"]
    full = "Of course, sir. Shall I ring that number now?"
    async def streaming_agent(hass, **kwargs):
        on_delta = kwargs.get("on_text_delta")
        if on_delta is not None:
            on_delta(full)
        return full
    agent_mod.run_agent = streaming_agent

    # A VOICE turn (device_id present) that passes the strict gate ("are" is a
    # question-start) and whose reply invites a follow-up (ends with "?").
    user_input = types.SimpleNamespace(
        text="are you able to place calls?", device_id="sat-dev-kitchen",
        conversation_id="voice", language="en", context={})

    result = asyncio.run(agent._handle_message_impl(user_input, _ChatLog()))

    # The grace is filed under the REAL satellite device so the owner's immediate
    # answer survives the strict gate — never None (which silently records nothing).
    assert noted == ["sat-dev-kitchen"], noted
    assert result.continue_conversation is True


def test_streaming_skipped_when_reply_routes_to_separate_speaker(monkeypatch):
    """Regression: with streaming_reply on, a VOICE turn whose satellite is paired
    to a SEPARATE room speaker must NOT stream into HA's chat log — HA would speak
    it on the mic box, not the paired speaker (the owner's "it routed to the
    satellite instead of the designated speaker" silence). Streaming is skipped so
    the Cast path plays the whole answer on the paired speaker."""
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    agent._opt = lambda key, default=None: {
        "barge_in": False, "relevance_gate": True}.get(key, default)
    agent._in_quiet_hours = lambda: False
    agent._media_playing_near = lambda device_id, exclude=None: False
    agent.hass.data = {"jarvis": {"entry-1": {
        "runtime_config": {"streaming_reply": True}}}}

    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    async def unhandled_local(*args, **kwargs):
        return types.SimpleNamespace(handled=False, text="")
    local_engine.try_local = unhandled_local

    # This satellite is paired to a real room speaker, reachable (FakeHass states
    # return state="idle").
    ar = sys.modules[f"{mod.__package__}.audio_routing"]
    ar.reply_target = lambda *a, **k: "media_player.bedroom_speaker"

    announced = []
    mod.async_announce = lambda hass, text, tts, speakers, **k: announced.append(
        (text, tts, list(speakers)))

    # If streaming were (wrongly) attempted, the chat log would receive deltas.
    streamed_deltas = []
    class _ChatLog:
        async def async_add_delta_content_stream(self, agent_id, stream):
            async for d in stream:
                if "content" in d:
                    streamed_deltas.append(d["content"])

    full = "The bedroom lights are on, sir."
    agent_mod = sys.modules[f"{mod.__package__}.agent"]
    async def streaming_capable_agent(hass, **kwargs):
        # Streams when asked — so if the turn WRONGLY streams, deltas appear.
        on_delta = kwargs.get("on_text_delta")
        if on_delta is not None:
            on_delta(full)
        return full
    agent_mod.run_agent = streaming_capable_agent

    user_input = types.SimpleNamespace(
        text="are the bedroom lights on?", device_id="sat-dev-bedroom",
        conversation_id="voice", language="en", context={})

    result = asyncio.run(agent._handle_message_impl(user_input, _ChatLog()))

    # Streaming was skipped …
    assert streamed_deltas == [], streamed_deltas
    # … the whole reply was cast to the paired room speaker …
    assert announced and announced[0][2] == ["media_player.bedroom_speaker"], announced
    # … and since JARVIS cast it itself, the pipeline's own TTS is suppressed.
    assert result.response.speech == ""


def test_handle_message_salvages_when_agent_raises(monkeypatch):
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    calls = []

    async def local_sequence(hass, text, honorific, force=False, lang=None, device_id=None):
        calls.append(force)
        return types.SimpleNamespace(
            handled=force, text="Local salvage succeeded" if force else "")

    local_engine.try_local = local_sequence
    agent_mod = sys.modules[f"{mod.__package__}.agent"]

    async def fail_agent(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    agent_mod.run_agent = fail_agent
    user_input = types.SimpleNamespace(
        text="what is the history of the Roman empire", device_id=None,
        conversation_id="salvaged", language="en", context={})

    result = asyncio.run(agent._handle_message_impl(user_input))

    assert calls == [False, True]
    assert result.response.speech == "Local salvage succeeded"


def test_handle_message_accepts_and_declines_pending_offers(monkeypatch):
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    cognitive_core = sys.modules[f"{mod.__package__}.cognitive_core"]
    cognitive_core.get_pending_offer = lambda: {"offer": "routine"}

    async def accept_offer():
        return {"ok": True, "approvals": 2}

    declined = []

    async def decline_offer():
        declined.append(True)

    cognitive_core.accept_pending_offer = accept_offer
    cognitive_core.async_decline_pending_offer = decline_offer
    accepted = types.SimpleNamespace(
        text="yes", device_id=None, conversation_id="accepted",
        language="en", context={})
    accepted_result = asyncio.run(agent._handle_message_impl(accepted))
    assert accepted_result.response.speech == (
        "Done, sir. (A couple more times and I'll handle this automatically.)")

    declined_input = types.SimpleNamespace(
        text="no", device_id=None, conversation_id="declined",
        language="en", context={})
    declined_result = asyncio.run(agent._handle_message_impl(declined_input))
    assert declined_result.response.speech == "Understood, sir. I'll leave it."
    assert declined == [True]


def _load_dedup_helpers():
    """Exec the dedup/connectivity helpers in isolation so they can be tested
    without importing the full Home Assistant entity stack."""
    import ast, types
    src = SRC.read_text()
    tree = ast.parse(src)
    mod = types.ModuleType("conv_dedup_stub")
    mod.time = __import__("time")
    want_fns = {"_dedup_key", "_check_and_claim_dedup", "_record_dedup_response", "_is_connectivity_failure"}
    want_assign = {"_DEDUP_WINDOW", "_dedup_cache"}
    for n in tree.body:
        seg = None
        if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in want_assign for t in n.targets):
            seg = ast.get_source_segment(src, n)
        elif isinstance(n, ast.FunctionDef) and n.name in want_fns:
            seg = ast.get_source_segment(src, n)
        if seg is not None:
            exec(compile(seg, "<conv_dedup>", "exec"), mod.__dict__)
    mod._DEDUP_WINDOW = 4.0
    mod._dedup_cache = {}
    return mod


def test_dedup_claims_first_pipeline_and_caches_the_response():
    mod = _load_dedup_helpers()
    text = "Turn on the living room lights"

    assert mod._check_and_claim_dedup(text, "device-a") == (False, None)
    assert mod._check_and_claim_dedup(text, "device-b") == (True, None)

    mod._record_dedup_response(text, "Done, sir.")
    assert mod._check_and_claim_dedup(text, "device-c") == (True, "Done, sir.")
    assert mod._check_and_claim_dedup(text, "device-a") == (False, None)


def test_dedup_expires_stale_entries_and_allows_new_claims():
    mod = _load_dedup_helpers()
    text = "Lock the front door"
    key = mod._dedup_key(text)
    mod._dedup_cache[key] = (mod.time.time() - mod._DEDUP_WINDOW * 3, None, "device-1")

    assert mod._check_and_claim_dedup(text, "device-2") == (False, None)
    assert mod._dedup_cache[key][2] == "device-2"


def test_connectivity_failure_sentinel_only_matches_real_failure_phrases():
    mod = _load_dedup_helpers()
    assert mod._is_connectivity_failure(
        "I am unable to reach my reasoning systems because of connectivity issues while connecting to the model."
    ) is True
    assert mod._is_connectivity_failure("My reasoning systems are working fine.") is False
    assert mod._is_connectivity_failure("") is True


def test_direct_reasoning_skips_local_triage_and_goes_straight_to_agent(monkeypatch):
    """#469: with direct_reasoning ON, conversation input bypasses JARVIS's local
    engine (try_local / score_complexity) and goes STRAIGHT to the reasoning
    agent — for installs that front JARVIS with their own classifier. On the
    online path try_local is never consulted."""
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)
    # direct_reasoning ON; everything else keeps its default (relevance_gate True).
    agent._opt = lambda key, default=None: True if key == "direct_reasoning" else default

    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    local_calls = []
    async def spy_local(hass, text, honorific, force=False, lang=None, device_id=None):
        local_calls.append(force)
        return types.SimpleNamespace(handled=force, text="salvage" if force else "")
    local_engine.try_local = spy_local

    agent_mod = sys.modules[f"{mod.__package__}.agent"]
    agent_calls = []
    async def capture_agent(hass, **kwargs):
        agent_calls.append(kwargs)
        return "Reasoned answer."
    agent_mod.run_agent = capture_agent

    user_input = types.SimpleNamespace(
        text="what is the history of the Roman empire", device_id=None,
        conversation_id="direct", language="en", context={})
    result = asyncio.run(agent._handle_message_impl(user_input))

    assert result.response.speech == "Reasoned answer."
    assert agent_calls, "run_agent must be called in direct mode"
    assert local_calls == [], "try_local must NOT be consulted when direct_reasoning is on (online path)"


def test_local_first_still_default_when_direct_reasoning_off(monkeypatch):
    """Default (direct_reasoning OFF): the local engine stays primary — try_local
    is consulted before any escalation, exactly as before #469."""
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)   # _opt returns the default → direct_reasoning False

    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    local_calls = []
    async def spy_local(hass, text, honorific, force=False, lang=None, device_id=None):
        local_calls.append(force)
        return types.SimpleNamespace(handled=True, text="Handled locally.")
    local_engine.try_local = spy_local

    user_input = types.SimpleNamespace(
        text="turn on the kitchen light", device_id=None,
        conversation_id="local", language="en", context={})
    result = asyncio.run(agent._handle_message_impl(user_input))

    assert local_calls == [False], "try_local must be consulted first by default"
    assert "Handled locally." in result.response.speech


def test_media_near_excludes_satellites_own_speaker(monkeypatch):
    """#554: JARVIS casting its own reply onto the satellite's OWN speaker must
    not count as ambient media (which would flip the relevance gate to strict and
    drop the user's next turn); a different speaker in the area still does."""
    import sys
    import types

    mod = _load_conversation_module(monkeypatch)
    cc = sys.modules[f"{mod.__package__}.continued_conversation"]
    ar = sys.modules[f"{mod.__package__}.audio_routing"]
    cc.satellite_for_device = lambda hass, device_id: "assist_satellite.room"
    ar.entity_area = lambda hass, entity_id: "living_room"

    class FS:
        def __init__(self, s):
            self.state = s

    playing = {"id": None}

    class FakeHass:
        def __init__(self):
            self.data = {}
            self.states = types.SimpleNamespace(
                get=lambda e: FS("playing") if e == playing["id"] else None)

    agent = object.__new__(mod.JarvisAgent)
    agent.hass = FakeHass()
    agent.entry = types.SimpleNamespace(entry_id="e1")
    agent._rt_opt = lambda key, default=None: default          # no movie player
    agent._satellite_speaker = lambda device_id: "media_player.saschaball"

    # Only the satellite's OWN speaker is playing (JARVIS speaking) → not ambient.
    ar._entities_by_domain = lambda hass, domain: (
        ["media_player.saschaball"] if domain == "media_player" else [])
    playing["id"] = "media_player.saschaball"
    assert agent._media_playing_near("device-1") is False

    # A different speaker in the area playing (a real TV) → still ambient.
    ar._entities_by_domain = lambda hass, domain: (
        ["media_player.saschaball", "media_player.tv"]
        if domain == "media_player" else [])
    playing["id"] = "media_player.tv"
    assert agent._media_playing_near("device-1") is True


def test_relevance_gate_passes_non_english_commands_during_media():
    """#554 follow-up: a real command in a supported non-English language must
    pass even in strict mode (media playing). The gate now recognises the leading
    imperative in German/French/Spanish/Italian, not only English."""
    g = _load_gate_fn()
    for cmd in [
        "Mach LED aus", "Schalte das Licht ein", "Öffne die Tür",   # de
        "Allume la lumière", "Éteins la lampe", "Ferme les volets",  # fr
        "Enciende la luz", "Apaga las luces",                         # es
        "Accendi la luce", "Spegni le luci",                         # it
    ]:
        assert g(cmd, strict=True) is True, cmd
    # A non-command foreign fragment (no leading imperative, not a question) is
    # still dropped as ambient while media plays.
    assert g("ja genau das meinte ich auch", strict=True) is False


def test_llm_api_ids_defaults_to_assist_and_merges_extras(monkeypatch):
    """#564: _get_hass_api requests "assist" plus any configured extra HA LLM
    APIs. No extras keeps the bare "assist" string (common path unchanged); a
    list (options flow) or a CSV string (panel) both merge, de-duplicating
    "assist" and dropping blanks."""
    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)

    # Default: nothing configured → bare "assist" string.
    assert agent._llm_api_ids() == "assist"

    # List (options flow multi-select): merged, assist de-duplicated, blanks gone.
    agent._opt = lambda key, default=None: (
        ["assist", "mcp_x", "", "wiki"] if key == "extra_llm_apis" else default)
    assert agent._llm_api_ids() == ["assist", "mcp_x", "wiki"]

    # CSV string (panel text field): split on commas, trimmed.
    agent._opt = lambda key, default=None: (
        "mcp_x, wiki" if key == "extra_llm_apis" else default)
    assert agent._llm_api_ids() == ["assist", "mcp_x", "wiki"]

    # Empty / None → just "assist".
    for junk in ("", None, []):
        agent._opt = lambda key, default=None, _j=junk: (_j if key == "extra_llm_apis" else default)
        assert agent._llm_api_ids() == "assist"


def test_voip_call_turn_bypasses_ambient_gate_and_stays_full_duplex(monkeypatch):
    """#554: a voice turn arriving over a VoIP/SIP call is a caller speaking TO
    JARVIS over an open line — the ambient relevance gate must NOT drop it (even
    text that would be gated as ambient on an always-listening satellite), and the
    call is kept listening full-duplex (continue_conversation). The satellite path
    is unchanged: the same text is still gated there.
    """
    import asyncio
    import sys

    mod = _load_conversation_module(monkeypatch)
    # call_mode is a fresh module (the loader doesn't stub it) — stub it so one
    # device reads as a VoIP call and another as a wake-word satellite.
    cm = types.ModuleType(f"{mod.__package__}.call_mode")
    cm.is_call = lambda hass, device_id: device_id == "voip-phone"
    sys.modules[f"{mod.__package__}.call_mode"] = cm

    # call_policy gates what an answered call may reach; by default it DECLINES an
    # unconfigured call (that default-off ladder is pinned in test_call_policy.py).
    # This test isolates the #554 routing — gate bypass + full-duplex — so it stubs
    # the policy to the fully-enabled "control" tier: answering on, local engine run
    # (skip_local False), no tool/context restriction.
    cp = types.ModuleType(f"{mod.__package__}.call_policy")
    cp.DECLINE_TEXT = "I'm sorry, I can't take this call right now."
    cp.resolve = lambda hass: types.SimpleNamespace(
        mode="control", allowed_tools=None, minimal_context=False,
        skip_local=False, persona_note=None)
    sys.modules[f"{mod.__package__}.call_policy"] = cp

    agent = _make_dispatch_agent(mod)   # defaults → relevance_gate True, no media

    # Spy on the local engine: a gated turn returns BEFORE it; a heard turn reaches
    # it. (`response.speech` can't distinguish — a device_id turn routes its reply
    # to a speaker and silences the satellite either way.)
    local_engine = sys.modules[f"{mod.__package__}.local_engine"]
    seen = []

    async def spy_local(hass, text, honorific, force=False, lang=None, device_id=None):
        seen.append(text)
        return types.SimpleNamespace(handled=True, text=f"Handled: {text}")

    local_engine.try_local = spy_local

    ambient = "um so"   # fails _is_addressed_to_jarvis → ambient filler

    # Wake-word satellite: ambient text is gated → never reaches the engine.
    mod._dedup_cache.clear()
    sat = types.SimpleNamespace(text=ambient, device_id="sat-voice",
                                conversation_id="sat", language="en", context={})
    sat_result = asyncio.run(agent._handle_message_impl(sat))
    assert sat_result.response.speech == ""
    assert seen == [], "satellite ambient turn must be gated before the engine"

    # VoIP call: the SAME text bypasses the gate → the caller is heard, and the
    # line is kept open for the next turn.
    mod._dedup_cache.clear()
    call = types.SimpleNamespace(text=ambient, device_id="voip-phone",
                                 conversation_id="call", language="en", context={})
    call_result = asyncio.run(agent._handle_message_impl(call))
    assert seen == [ambient], "call turn must bypass the ambient gate and be heard"
    assert call_result.continue_conversation is True, "call stays full-duplex"


def _confirm_agent(monkeypatch, reply):
    """A dispatch agent whose model proposes a change and answers ``reply``."""
    import sys

    mod = _load_conversation_module(monkeypatch)
    agent = _make_dispatch_agent(mod)

    async def unhandled_local(*args, **kwargs):
        return types.SimpleNamespace(handled=False, text="")
    sys.modules[f"{mod.__package__}.local_engine"].try_local = unhandled_local
    ran, turns, problems = [], [], []

    async def propose(hass, **kwargs):
        turns.append(kwargs["user_input"].text)
        from importlib import import_module
        oc = import_module(f"{mod.__package__}.owner_confirm")

        async def run():
            ran.append(1)
            return True, "Done. Renamed the area to 'Studio'."
        problems.append(oc.propose(
            "Rename the area 'Playroom' to 'Studio'. Shall I go ahead?", "rename", run))
        if kwargs.get("on_text_delta"):
            kwargs["on_text_delta"](reply)
        return reply
    agent_mod = sys.modules[f"{mod.__package__}.agent"]
    agent_mod.run_agent = propose
    import contextlib
    agent_mod.requester_scope = lambda who: contextlib.nullcontext()

    def say(text, user="u1", **kw):
        import asyncio
        return asyncio.run(agent._handle_message_impl(types.SimpleNamespace(
            text=text, device_id=None, conversation_id="confirm", language="en",
            context=types.SimpleNamespace(user_id=user)), **kw)).response.speech
    say.agent, say.problems = agent, problems
    return say, ran, turns


def test_the_users_yes_runs_the_change_without_the_model(monkeypatch):
    say, ran, turns = _confirm_agent(monkeypatch, "Certainly, sir.")
    # The model never asked, so the question is added for it.
    assert "'Playroom' to 'Studio'. Shall I go ahead?" in say("rename the playroom")
    assert ran == []
    assert say("yes") == "Done. Renamed the area to 'Studio'."
    assert ran == [1] and turns == ["rename the playroom"]


def test_any_other_reply_drops_the_change(monkeypatch):
    say, ran, turns = _confirm_agent(monkeypatch, "Playroom to Studio, shall I?")
    say("rename the playroom")
    say("actually what is the history of the Roman empire")
    assert ran == [] and len(turns) == 2


def test_an_automation_cannot_leave_an_action_waiting(monkeypatch):
    say, ran, _ = _confirm_agent(monkeypatch, "Shall I?")
    assert "Playroom" not in say("rename the playroom", user=None)
    assert "nobody" in say.problems[0]
    say("yes")
    assert ran == []


def test_a_streamed_reply_speaks_the_question_too(monkeypatch):
    say, ran, _ = _confirm_agent(monkeypatch, "Certainly, sir.")
    say.agent.hass.data = {"jarvis": {"entry-1": {
        "runtime_config": {"streaming_reply": True}}}}
    spoken = []

    class _ChatLog:
        async def async_add_delta_content_stream(self, agent_id, stream):
            async for delta in stream:
                spoken.append(delta.get("content") or "")
    say("rename the playroom", chat_log=_ChatLog())
    assert "".join(spoken) == ("Certainly, sir. Rename the area 'Playroom' to "
                               "'Studio'. Shall I go ahead?")
    say("yes")
    assert ran == [1]
