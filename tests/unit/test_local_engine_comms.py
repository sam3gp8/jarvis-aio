"""Call / text commands must reach the Main Agent (where place_call and
send_text live), never the fast reflex lane or a local template. score_complexity
scores a comm imperative above the fast-lane threshold (70) so both the try_local
gate and fast_tier_target defer it to the full agent — and a sentence that merely
mentions a phone does not escalate."""
import pytest

THRESHOLD = 70   # fast_chat_max_complexity default; also the try_local LLM gate


@pytest.fixture
def le(load):
    return load("local_engine")


@pytest.mark.parametrize("cmd", [
    "call 5551234567",
    "call Mum",
    "phone him",
    "dial 555-0142",
    "give them a call",
    "give Dad a ring",
    "place a call to the plumber",
    "text Mum I'm running late",
    "send a text to the sitter",
    "send her a message",
    "sms 5550001111 the code",
])
def test_comm_imperatives_escalate_to_main_agent(le, cmd):
    assert le.score_complexity(cmd) >= THRESHOLD


def test_mixed_command_still_escalates_despite_device_words(le):
    # "turn off" would reduce the score; the comm imperative must win so the text
    # actually goes out.
    assert le.score_complexity("call Mum then turn off the lights") >= THRESHOLD
    assert le.score_complexity("turn off the porch light and text me when it's off") >= THRESHOLD


@pytest.mark.parametrize("phrase", [
    "recall my last reminder",         # "recall" contains "call" but isn't an imperative
    "install the update",
    "is the ring doorbell online?",    # "ring" only counts in "give … a ring"
    "what's the weather like outside",
    "turn off the kitchen lights",
    "who's home right now",
])
def test_non_comm_phrases_do_not_falsely_escalate(le, phrase):
    assert le.score_complexity(phrase) < THRESHOLD
