"""Fake update (`04-security-privacy.md` §3).

> A malicious installer or update -- signed releases, a signed update manifest,
> a per-user install that never elevates.

Half of that arrives with a certificate Scout does not have yet (T3.21), and
`07-quality.md` §11 is explicit that the friends beta ships unsigned. What can
be enforced now is the other half, and it is not nothing:

1. **There is no update channel to spoof.** The shell has no updater, the
   release publishes no manifest, and updating is downloading an installer by
   hand. A channel that exists but is unverified is worse than none, because
   the user believes updates are handled.
2. **The installer never elevates.** A per-user install, in the user's own
   profile, with no administrator prompt -- in the build manifest as well as in
   the code, since a manifest that asks prompts before any of Scout's own code
   runs.
3. **What Scout does download, it verifies.** Onboarding fetches 215 MB of
   model weights (T2.41), which is the one thing an installed Scout pulls from
   the internet. Every file is pinned to a digest, the URL must be https, and a
   mismatch leaves nothing behind.

4. **What a release is can be checked.** Windows warns about the real installer
   too, so the warning tells nobody anything. Each release carries its SHA-256
   sums and a signed statement of which workflow built it (T2.73).

So this file reads the repository and exercises the one downloader there is.
The parts that are still missing fail nothing here; they are recorded against
T3.18 and T3.21 in `tasks.md` and named in `07-quality.md` §11.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
import urllib.request
from pathlib import Path

import pytest

from scout import models

ROOT = Path(__file__).resolve().parent.parent.parent
CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
CARGO = ROOT / "desktop" / "src-tauri" / "Cargo.toml"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
QUALITY = ROOT / "docs" / "specs" / "07-quality.md"


def bundle() -> dict[str, object]:
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    assert isinstance(conf["bundle"], dict)
    return conf["bundle"]


# --- 1. No channel to spoof -------------------------------------------------


def test_the_shell_has_no_updater() -> None:
    """`tauri-plugin-updater` is how a Tauri app updates itself.

    It is not a dependency, so there is no code path that fetches a manifest,
    compares versions and installs anything -- which means there is nothing for
    a forged manifest to talk to.
    """
    cargo = tomllib.loads(CARGO.read_text(encoding="utf-8"))
    dependencies = cargo["dependencies"]
    assert isinstance(dependencies, dict)
    assert not [name for name in dependencies if "updater" in name]


def test_nothing_configures_an_update_endpoint() -> None:
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    assert "updater" not in json.dumps(conf), "an endpoint with no signature check"


def test_the_release_publishes_no_update_manifest() -> None:
    """§8 verifies a signature before anything is installed. Until something can
    sign it, publishing `latest.json` would be publishing an unverified one."""
    text = RELEASE.read_text(encoding="utf-8")
    published, _, explained = text.partition("The update manifest")
    assert "latest.json" not in published
    assert "T3.18" in explained, "the gap is named, not silently left"


def test_the_release_is_drafted_for_a_person_to_look_at() -> None:
    assert "--draft" in RELEASE.read_text(encoding="utf-8")


def test_the_beta_says_in_writing_that_updates_are_manual() -> None:
    """A user who thinks updates are automatic will not go looking for one."""
    text = QUALITY.read_text(encoding="utf-8").lower()
    assert "manual" in text
    assert "unsigned" in text


# --- 4. What a release is can be checked ------------------------------------


def _job(name: str) -> str:
    """One job of the release workflow, as text."""
    text = RELEASE.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    return re.split(r"^  (?=[a-z]+:$)", text, flags=re.MULTILINE)[
        [match.group(1) for match in re.finditer(r"^  ([a-z]+):$", text, re.MULTILINE)].index(name)
        + 1
    ]


def test_a_release_publishes_its_checksums() -> None:
    assert "SHA256SUMS" in _job("build"), "summed where it was built"
    publish = _job("publish")
    assert publish.index("sha256sum --check") < publish.index("gh release create")
    assert "release/*" in publish[publish.index("gh release create") :], "and attached"


def test_a_release_says_which_workflow_built_it() -> None:
    publish = _job("publish")
    assert publish.index("actions/attest-build-provenance@") < publish.index("gh release create")
    assert "id-token: write" in publish
    assert "attestations: write" in publish


def test_nothing_that_builds_may_sign() -> None:
    """The build runs what npm, PyPI and crates.io sent. The right to sign as
    this repository belongs to the job that runs none of it."""
    before_publish = RELEASE.read_text(encoding="utf-8").split("\n  publish:\n", 1)[0]
    assert "id-token" not in before_publish
    assert "attestations" not in before_publish


def test_the_release_tells_the_user_how_to_check_it() -> None:
    notes = _job("publish")
    assert "Get-FileHash" in notes
    assert "gh attestation verify" in notes


def test_what_is_uploaded_is_where_the_publish_step_looks() -> None:
    """Several upload paths keep the folders below the one they share, so the
    installer would arrive six folders down from where `gh` looks for it."""
    upload = _job("build").split("name: Upload the build", 1)[1]
    assert re.findall(r"^ +path: (.+)$", upload, re.MULTILINE) == ["release/*"]


# --- 2. The installer never elevates ----------------------------------------


def test_the_installer_is_per_user() -> None:
    windows = bundle()["windows"]
    assert isinstance(windows, dict)
    nsis = windows["nsis"]
    assert isinstance(nsis, dict)
    assert nsis["installMode"] == "currentUser"


def test_the_packaged_core_does_not_ask_for_administrator() -> None:
    """In the executable's own manifest, not only in Scout's code."""
    spec = (ROOT / "packaging" / "scout-core.spec").read_text(encoding="utf-8")
    assert "uac_admin=False" in spec
    assert "uac_uiaccess=False" in spec


@pytest.mark.parametrize("word", ["requireAdministrator", "highestAvailable", "runas"])
def test_nothing_in_the_shell_asks_to_be_elevated(word: str) -> None:
    for path in (ROOT / "desktop" / "src-tauri" / "src").rglob("*.rs"):
        assert word not in path.read_text(encoding="utf-8"), f"{path.name} asks for elevation"


# --- 3. What is downloaded is verified --------------------------------------


def test_every_pinned_model_has_a_digest_and_an_https_url() -> None:
    for model in models.required():
        assert model.pinned, f"{model.name} has no digest"
        assert len(model.sha256) == 64
        assert model.url.startswith("https://"), model.url


def test_a_model_that_does_not_match_its_digest_is_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fake-update case as it exists today: a tampered download.

    Swapped weights are not a cosmetic problem -- an ONNX graph is executed, so
    a replaced model is replaced code.
    """
    served = b"not the model you asked for"
    wanted = models.Model(
        name="whisper-base",
        file="whisper.onnx",
        url="https://example.test/whisper.onnx",
        sha256=hashlib.sha256(b"the real one").hexdigest(),
        expected_bytes=len(served),
    )
    destination = tmp_path / wanted.file

    class Response:
        def __init__(self) -> None:
            self._at = 0

        def read(self, size: int = -1) -> bytes:
            chunk = served[self._at :] if size < 0 else served[self._at : self._at + size]
            self._at += len(chunk)
            return chunk

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=0: Response(),  # noqa: ARG005
    )

    with pytest.raises(models.DownloadError, match=r"does not match models\.toml"):
        models.fetch(wanted, destination, on_progress=lambda _: None, index=1, of=1)

    assert not destination.exists(), "a file that failed its digest was left on disk"
    assert list(tmp_path.glob("*.part")) == [], "a partial download was left behind"


def test_a_model_without_a_digest_is_not_downloaded_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused before the request, not after: an unpinned entry in the registry
    is a way to make Scout fetch an arbitrary file, whatever it turns out to
    contain."""

    def never(request: object, timeout: float = 0) -> object:
        raise AssertionError("an unpinned model must not be requested")

    monkeypatch.setattr(urllib.request, "urlopen", never)
    unpinned = models.Model(
        name="whatever",
        file="whatever.onnx",
        url="https://example.test/whatever.onnx",
        sha256="",
        expected_bytes=0,
    )

    with pytest.raises(models.DownloadError):
        models.fetch(
            unpinned, tmp_path / "whatever.onnx", on_progress=lambda _: None, index=1, of=1
        )


def test_a_model_url_that_is_not_https_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(request: object, timeout: float = 0) -> object:
        raise AssertionError("a plain-http model must not be requested")

    monkeypatch.setattr(urllib.request, "urlopen", never)
    insecure = models.Model(
        name="whatever",
        file="whatever.onnx",
        url="http://example.test/whatever.onnx",
        sha256="f" * 64,
        expected_bytes=1,
    )

    with pytest.raises(models.DownloadError):
        models.fetch(
            insecure, tmp_path / "whatever.onnx", on_progress=lambda _: None, index=1, of=1
        )
