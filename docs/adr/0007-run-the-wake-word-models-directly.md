# ADR 0007 — Run the openWakeWord models directly, not the package

- **Status:** Accepted
- **Date:** 2026-12-22
- **Source:** `docs/design/scout-design-spec.md` → Personality and wake word, Tech stack (Wake word), Models
- **Specs:** `docs/specs/02-architecture.md`, `docs/specs/04-security-privacy.md`, `docs/specs/features/F1-activation.md`

## Context

The design spec names openWakeWord for the wake word: free, on the device, with
a pretrained "Hey Jarvis" to fall back on and a path to a custom "Hey Scout".
That settles *what* detects the phrase. It does not settle *how* the core runs
it, and there are two ways.

The `openwakeword` package wraps the models in a `Model` class with its own
audio buffering and model downloading. It is the obvious choice and the one most
projects make.

Its base dependencies are `onnxruntime`, `scipy`, `scikit-learn`, `tqdm` and
`requests`. The core already has onnxruntime for Silero (T1.2); the other four
are new, and scipy plus scikit-learn are around 100 MB installed. The package
also downloads its models itself, into its own directory, on first use.

Two commitments make that second point matter more than the size. The design
spec says models are "downloaded on first run from pinned URLs and checked
against SHA-256 hashes", and `04-security-privacy.md` treats a model as a
supply-chain dependency (LLM03). `models.toml` and `scripts/fetch_models.py`
exist to keep that promise: an entry with no pinned digest is refused, and a
download that does not match is deleted.

A library that fetches its own models does not pass through any of that.

## Decision

Run the three ONNX graphs directly in `core/scout/audio/wake_word.py`, the same
way the core already runs Silero:

    1280 int16 samples
      -> melspectrogram.onnx  -> 8 mel frames of 32 bins
      -> embedding_model.onnx -> one 96-value embedding per 76 mel frames
      -> the wake-word model  -> one score per 16 embeddings

The models are openWakeWord's own, from its `v0.5.1` release, listed in
`models.toml` with a pinned digest each. The package is not a dependency.

What is **not** reimplemented: training. A custom model is still trained with
openWakeWord's own tooling, which is the part of the project that genuinely has
no substitute.

## Consequences

**Good**

- Every model Scout loads goes through one digest check, with no second path
  that bypasses it.
- Four dependencies and about 100 MB stay out of a core that targets an 8 GB
  laptop, and out of the installer.
- One ONNX runner pattern for both the voice detector and the wake word, which
  is one thing for a reviewer to understand rather than two.
- Buffering is ours and bounded on purpose: under one chunk of audio, one
  embedding window of mel frames, 16 embeddings. `F1-activation.md` §7 requires
  a buffer that holds no more than the phrase needs, and this is where that is
  enforced.
- The detector can be driven frame by frame from the same 512-sample frames the
  capture path already produces.

**Bad / costs**

- The pipeline's constants — 1280 samples, 76 mel frames, a step of 8, 16
  embeddings, and the `mel / 10 + 2` scaling the models are trained on — are
  ours to get right. Get one wrong and the detector does not fire at all, or
  fires constantly.
- Improvements to the package's buffering or its newer inference paths do not
  arrive for free.
- The release the models come from is pinned by tag, so a newer model version is
  a deliberate change rather than an upgrade.

**Mitigation.** The constants are named and commented at the point of use, and
`tests/integration/test_wake_word_model.py` runs the real models against a real
recording of the phrase. That test is what stands between a wrong constant and a
wake word that silently never works; it is skipped where the models are not
installed, which includes CI.

It earned its place immediately. The first version of this pipeline passed every
unit test and heard nothing at all, for two reasons the recording exposed at
once:

- **A chunk needs the previous chunk's tail.** 1280 samples alone give the mel
  stage enough for five frames; with 480 samples of overlap in front they give
  eight. Without the overlap the pipeline needed 3.2 s of audio before it could
  score anything.
- **The buffers must start primed, not empty.** The decision window is about
  1.4 s, so an empty pipeline is deaf for its first second and a half, and a
  phrase shorter than the window is never scored at all. Filling the buffers
  with silence on reset — what openWakeWord's zero-filled buffers amount to —
  fixes both, and costs about ten milliseconds once.

A third bug surfaced in the measurements rather than the tests: a score of
exactly 0.0 was being discarded by an `or`, so the detector reported "still
filling up" when it meant "nothing heard". The recording produces eight such
scores, and a test now asserts they survive.

With all three fixed, the matching model scores **1.000** on the recording and
the other model scores **0.000** on the same audio, at 1.3 ms per 32 ms frame on
one core.

## Alternatives considered

- **The `openwakeword` package.** Less code and the maintainer's own buffering,
  against four dependencies, 100 MB, and a model download that misses the digest
  check. Rejected on the last point more than the first two.
- **Picovoice Porcupine**, the design spec's named fallback. Better accuracy and
  a trained "Hey Scout" without a training run, but it needs an access key and a
  per-user licence, which breaks "no account needed" and the offline promise.
- **No wake word, hotkey only.** Simpler and what the spec already makes the
  default. It drops a P0 story — "as a user with my hands full" — so it is not a
  decision this ADR can make.
