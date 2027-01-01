# JARVIS Voice Recognition — Setup

JARVIS can know who it's talking to by **voice**, fuse that with who's home and
who's on camera, and **learn people's voices over time** from ordinary
conversation. This is the setup guide.

## How it's put together

The simplest, most robust setup does **not** run a speaker-embedding model inside
Home Assistant at all. Instead a dedicated speaker-recognition service does the
embedding + enrollment and publishes *who is speaking* to Home Assistant; JARVIS
**consumes** that signal and feeds it into its identity resolver's voice tier (the
strongest tier). (If you'd rather keep everything in-process, JARVIS can also do
the embedding itself on numpy alone — see *Alternative: JARVIS's own in-process
speaker ID* below.)

```
  Voice satellite / Assist audio
            │
            ▼
  Speaker-recognition service          ← does the ML (embeddings, enrollment)
  (VoiceBM · speaker-recognition · …)
            │  publishes "current speaker" to HA
            ▼
  binary_sensor.<person>_voice  /  sensor.current_speaker
            │
            ▼
  JARVIS identity resolver  ──►  voice + presence + face  ──►  who you are
```

You supply the service; JARVIS supplies the fusion and the personalization
(per-person memory, routines, command attribution) it already has.

## Step 1 — Run a speaker-recognition service

Any backend works as long as it surfaces the current speaker as an HA entity.
Two good options:

- **VoiceBM** — `github.com/cybericebyte/VoiceBM`. Sherpa-ONNX, **CPU-only**,
  publishes over MQTT with HA discovery. Gives you a per-person
  `binary_sensor.<person>_voice` (ON while they speak) and a current-speaker
  sensor, plus a built-in enrollment/review flow. Closest fit.
- **speaker-recognition** — `github.com/EuleMitKeule/speaker-recognition`.
  Resemblyzer, runs as a Home Assistant **add-on** + integration exposing a
  current-speaker sensor, with `/train` and `/recognize` REST endpoints.

Install and enroll a couple of voices per their instructions, then confirm the
entity exists in **Developer Tools → States** (e.g. `binary_sensor.sam_voice`
flips ON when Sam speaks, or `sensor.current_speaker` shows a name).

> GPU note: neither service *requires* a GPU (both default to CPU/ONNX). Your
> Ollama GPU is free to keep serving the LLM. If you later want faster or
> higher-accuracy embeddings, point the service's model at the GPU — that's a
> service-side change, independent of JARVIS.

## Step 2 — Point JARVIS at it

In **Settings → Devices & Services → JARVIS → Configure → Identity**:

- **Enable the voice tier** — turn on *voice fingerprint* (`identity_voice_fingerprint`).
- **Voice recognition source** (`voice_recognition_source`) — one of:
  - a glob for per-person sensors: `binary_sensor.*_voice` (VoiceBM style), or
  - a single current-speaker sensor: `sensor.current_speaker`.

That's it — JARVIS now weights voice most heavily, and falls back to who's home /
who's on camera when the voice is uncertain, so it degrades gracefully.

**Confidence:** if your source publishes a confidence/score attribute JARVIS uses
it (accepts 0–1 or 0–100); otherwise it uses `voice_recognition_confidence`
(default 0.85).

## Step 3 — Learn voices over time (hands-free enrollment)

The service does the enrolling, but the hard part is the **label** — *who* is this
unknown voice? JARVIS already knows the answer when you're the only one home or a
camera just recognized your face. So when JARVIS is confident who's speaking from
those signals but the voice service doesn't recognize the voice yet, it fires:

```
event: jarvis_voice_enroll_candidate
data:  { person: "sam", device_id: "…" }
```

Wire that to your service's enrollment so profiles build themselves from normal
conversation. Example (VoiceBM, enrolling the pending sample under the named
person):

```yaml
automation:
  - alias: "JARVIS · auto-enroll voice"
    trigger:
      - platform: event
        event_type: jarvis_voice_enroll_candidate
    action:
      # Enroll VoiceBM's pending utterance under the person JARVIS identified.
      # (Use your service's actual enroll service / MQTT command.)
      - service: mqtt.publish
        data:
          topic: "voicebm/enroll"
          payload: "{{ trigger.event.data.person }}"
```

For `speaker-recognition`, call its `/train` with the pending sample tagged with
`trigger.event.data.person` instead.

Auto-flagging is rate-limited (once per person per 5 minutes) and can be turned
off with **Auto-flag voices to enroll** (`voice_recognition_auto_enroll`).

## Alternative: JARVIS's own in-process speaker ID (no external service)

If you don't want to run a separate speaker-recognition service, JARVIS can do
the biometrics **itself**, entirely inside Home Assistant. It's **opt-in, off by
default, and fail-open**: nothing captures audio, loads a model, or changes
identity until you enable it, and if anything is missing the whole path simply
stays inert. Voiceprints are stored as **embeddings, never audio**.

**Runs on any Home Assistant install, with nothing to install.** The embedding
model runs on **numpy alone** — no ONNX runtime, no native wheel. (Home
Assistant's container is Alpine/musl and has no ONNX-runtime wheel, so a true
ONNX engine can't be installed on HAOS/Container/Supervised at all; the numpy
engine sidesteps that.) The model itself is a small frozen graph exported from an
Apache-2.0 **WeSpeaker VoxCeleb** model, and the engine is validated **bit-for-bit
identical** to the reference `sherpa-onnx` extractor — so recognition quality is
that of a production speaker engine, just running in HA's own Python.

**How it works:** JARVIS registers an optional **STT "tee"**. When you select it
as your Assist pipeline's speech-to-text, it passes the audio straight through to
a *delegate* STT (Whisper/cloud) for the real transcription — adding no latency —
and keeps a copy to turn into a voiceprint in a background task (~0.2–1s, off the
critical path). The result only identifies a resident above a confidence bar; a
weaker match is shown as a *guess* and **never** stands a security/intrusion alert
down.

### Step A — Turn it on (JARVIS panel → Faces → Voices)

Open the JARVIS panel, go to the **Faces** tab, and find the **Voices** card:

1. Toggle **Identify speakers in-process** on.
2. The card shows **○ speaker model not installed** with a **⬇ Download model
   (~12 MB)** button — click it. JARVIS fetches the frozen model into
   `<config>/jarvis/models/` once (it also auto-downloads on the next restart if
   you skip the button). When it reads **● speaker-ID engine ready (local ·
   numpy)**, you're set. Offline? The engine stays inert and voice control is
   unaffected; retry the download when you're back online.
3. Set **Delegate STT entity** to your existing speech-to-text (e.g.
   `stt.faster_whisper`) — the tee hands transcription to it unchanged.
4. Leave **Model folder** blank for the default, or point it at your own.

### Step B — Select the tee in your Assist pipeline

In **Settings → Voice assistants → (your pipeline) → Speech-to-text**, choose
**JARVIS Speaker-ID**. It delegates transcription to the STT from Step A, so your
words are transcribed exactly as before — JARVIS just also listens for *who* said
them. (This entity only appears once local voice ID is on, a delegate is set, and
the model is installed.)

### Step C — Enroll voices

In the **Voices** card, type a resident's name, click **🎤 Record & enroll**, and
speak for a few seconds. Repeat a couple of times per person (≥2 samples is the
default bar for a *trusted* match). Use **🎤 Identify** to test — it records a clip
and tells you who JARVIS thinks it is, and whether that's a confident match or a
guess. Hands-free enrollment (the `jarvis_voice_enroll_candidate` event in Step 3)
works here too.

### Trusted vs. guess (the safety gate)

A match becomes **trusted** — and may feed the identity voice tier and stand an
intrusion alert down — only when cosine similarity ≥ `voice_local_trust_threshold`
**and** the person has ≥ `voice_local_min_samples` enrolled samples. Anything from
`voice_local_guess_threshold` up to that bar is a **guess**: shown in the panel,
useful context, but never trusted for security. An external
`voice_recognition_source` (Step 1–3), if configured, always takes precedence over
the in-process result.

### In-process config reference

| Key | Default | Meaning |
|---|---|---|
| `voice_recognition_local` | `false` | Master enable for in-process speaker ID |
| `voice_recognition_delegate_stt` | — | STT entity the tee delegates transcription to (required) |
| `voice_embedding_model_path` | `<config>/jarvis/models` | Folder holding the frozen model (`speaker_graph.json` + `speaker_weights.npz`); blank = default |
| `voice_local_trust_threshold` | `0.75` | Cosine ≥ this (with enough samples) = trusted |
| `voice_local_guess_threshold` | `0.55` | Cosine ≥ this = panel-only guess |
| `voice_local_min_samples` | `2` | Enrolled samples required before a match can be trusted |

### Troubleshooting

- **"speaker model not installed"** — click **⬇ Download model**, or check the HA
  log for `speaker model` lines if the download failed (it retries on restart). To
  install it by hand, drop `speaker_graph.json` + `speaker_weights.npz` into
  `<config>/jarvis/models/`.
- **"model on disk, engine not active yet"** — reload the JARVIS integration (or
  restart HA) so the speaker-ID STT registers.
- **"JARVIS Speaker-ID" isn't in the STT list** — it only registers when local
  voice ID is on, a delegate STT is set, and the model is installed.
- **Never a confident match** — enroll more samples per person, or lower
  `voice_local_trust_threshold` slightly; very short commands ("yes") carry too
  little voice to identify, so the clip needs ~1s+ of speech.
- **It transcribes but never identifies** — the embed runs in the background after
  transcription; check the HA log for `speaker` lines.

### Model & license

The in-process engine runs a speaker-embedding model from the **WeSpeaker**
project (`wenet-e2e/wespeaker`, Apache-2.0), trained on **VoxCeleb**
(CC-BY-4.0). JARVIS ships only a *frozen export* of that model (a numpy graph +
weights) and fetches it at runtime over `raw.githubusercontent.com`, pinned to a
fixed commit (`MODEL_REF` in `speaker_model.py`). The model is **not** kept in
the integration's own tree, so HACS never downloads it as part of the integration
or offers it as an update. Each file is verified against a pinned SHA-256 after
download, so a corrupt or tampered copy is rejected rather than loaded.
Redistribution is under those licenses, with attribution to WeSpeaker and
VoxCeleb. The numpy engine is validated bit-for-bit against the reference
`sherpa-onnx` extractor, so identification quality matches that production engine
exactly.

> Maintainer note — to swap the model: commit the new `speaker_graph.json` +
> `speaker_weights.npz` (any path; they do not need to stay in the repo tree, the
> pinned commit keeps serving them), then update `MODEL_REF` and the two SHA-256
> pins in `speaker_model.py` together. Keep the files out of `custom_components/`
> so the HACS download stays lean.

## Config reference

| Key | Default | Meaning |
|---|---|---|
| `identity_voice_fingerprint` | `false` | Master enable for the voice tier |
| `voice_recognition_source` | — | Current-speaker sensor id, or a glob like `binary_sensor.*_voice` |
| `voice_recognition_confidence` | `0.85` | Fallback score when the source carries none |
| `voice_recognition_auto_enroll` | `true` | Fire `jarvis_voice_enroll_candidate` for hands-free learning |
| `voice_recognition_local` | `false` | Use JARVIS's own in-process speaker ID (see the section above) |
| `identity_min_confidence` | `0.45` | Below this, JARVIS says "unknown" rather than guess |

## How JARVIS uses the result

Once JARVIS knows who's speaking, everything per-person it already does kicks in:
commands are attributed to the right person, *their* preferences and facts surface
(and stay private from other residents), and the routines it learns are filed
under the right person. Voice just makes that attribution far more reliable than
presence + face alone.
