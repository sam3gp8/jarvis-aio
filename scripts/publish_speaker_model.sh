#!/usr/bin/env bash
# Publish the speaker-recognition model as a pinned GitHub release asset.
#
# JARVIS's in-process speaker ID (speaker_nn.py) fetches this model at runtime and
# verifies every file against a SHA-256 pinned in speaker_model.py. The model is
# deliberately NOT committed to the repo (it is ~12 MB of weights), so it ships as
# an asset on a NON-VERSION pre-release. The non-version tag + prerelease + not-latest
# flags are what stop HACS from ever offering this as a JARVIS integration update.
#
# Run this once (repo owner / maintainer) after obtaining the two model files.
# It is idempotent and safe to re-run: it creates the release if missing, (re)uploads
# the assets, and re-downloads them to confirm the bytes match the pinned hashes.
#
# Usage:
#   scripts/publish_speaker_model.sh [speaker_graph.json] [speaker_weights.npz]
#
# Requires: gh (authenticated: `gh auth login`), sha256sum, a writable clone of the repo.
set -euo pipefail

REPO="sam3gp8/jarvis-aio"
TAG="speaker-model-wespeaker-v1"
GRAPH="${1:-speaker_graph.json}"
WEIGHTS="${2:-speaker_weights.npz}"

# Pinned SHA-256 — MUST match _ASSETS in custom_components/jarvis/speaker_model.py.
GRAPH_SHA="935dbfaaedc6fb21e221ee2642d8ed39ed6e04d5014af71c9da9b2840f8b867f"
WEIGHTS_SHA="22d738f6cfed438d34ec660b3fa4caaee0c9f0cee7bd37894ce8bf8c4d965f9e"

check_sha() {  # file expected_sha
  local got
  got=$(sha256sum "$1" | awk '{print $1}')
  if [ "$got" != "$2" ]; then
    echo "SHA-256 MISMATCH for $1" >&2
    echo "  expected: $2" >&2
    echo "  got:      $got" >&2
    exit 1
  fi
  echo "  ok  $1  ($got)"
}

echo "==> Verifying local files against the pinned hashes"
[ -f "$GRAPH" ]   || { echo "missing: $GRAPH" >&2; exit 1; }
[ -f "$WEIGHTS" ] || { echo "missing: $WEIGHTS" >&2; exit 1; }
check_sha "$GRAPH" "$GRAPH_SHA"
check_sha "$WEIGHTS" "$WEIGHTS_SHA"

echo "==> Ensuring the pre-release exists ($TAG)"
if gh release view "$TAG" --repo "$REPO" >/dev/null 2>&1; then
  echo "  release already exists — reusing it"
else
  gh release create "$TAG" --repo "$REPO" \
    --prerelease --latest=false \
    --title "Speaker model — WeSpeaker v1 (data asset, not a JARVIS version)" \
    --notes "Speaker-recognition model for JARVIS AIO's in-process speaker ID (speaker_nn.py). Fetched at runtime into <config>/jarvis/models/ and verified against a pinned SHA-256. This is NOT a JARVIS version — it is a data asset on a non-version pre-release so HACS never offers it as an integration update.

Assets:
- speaker_graph.json  sha256 $GRAPH_SHA
- speaker_weights.npz sha256 $WEIGHTS_SHA

Model & license: derived from a WeSpeaker VoxCeleb ResNet34-LM speaker-embedding model. WeSpeaker code is Apache-2.0; VoxCeleb-trained weights follow CC-BY-4.0. Credit to the WeSpeaker authors (https://github.com/wenet-e2e/wespeaker) and the VoxCeleb dataset. Only the frozen graph and numeric weights are redistributed here — no model source or audio."
  echo "  created"
fi

echo "==> Uploading assets (names must be exactly these)"
gh release upload "$TAG" "$GRAPH" "$WEIGHTS" --repo "$REPO" --clobber
# Keep the on-release asset names canonical even if the local files were renamed.
echo "  uploaded"

echo "==> Re-downloading from the release and re-checking hashes"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
gh release download "$TAG" --repo "$REPO" \
  --pattern 'speaker_graph.json' --pattern 'speaker_weights.npz' \
  --dir "$tmp" --clobber
check_sha "$tmp/speaker_graph.json" "$GRAPH_SHA"
check_sha "$tmp/speaker_weights.npz" "$WEIGHTS_SHA"

echo
echo "Done. JARVIS will fetch from:"
echo "  https://github.com/$REPO/releases/download/$TAG/speaker_graph.json"
echo "  https://github.com/$REPO/releases/download/$TAG/speaker_weights.npz"
