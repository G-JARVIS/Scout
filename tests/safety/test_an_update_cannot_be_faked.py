"""Fake update (`04-security-privacy.md` §3).

> A malicious installer or update -- signed releases, a signed update manifest,
> a per-user install that never elevates.

Now that there is an update channel (T3.18), what stands behind it is this:

1. **Only Scout's key makes an update.** The installer is checked against a public
   key in the app, and so is the version it was signed as, so an old installer
   cannot be offered as a new one. Scout never goes back a version. The refusals
   themselves are run in `desktop/src-tauri/src/updates.rs` and `remote.rs`,
   against the real updater and a server on this computer; what is checked here is
   that nothing was set up to get round them.
2. **Nothing is installed without a click**, and a page or a plugin has no way to
   make one.
3. **The keys are kept apart.** No private key is in the repository, no job that
   runs a dependency's code can sign, and no job that signs can publish.
4. **What a release is can be checked** by somebody who was sent an installer
   (T2.73).
5. **The installer never elevates**, in its manifest as well as in the code.
6. **What else Scout downloads, it verifies**: every model is pinned to a digest,
   and a mismatch leaves nothing behind.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

import pytest

from scout import models

ROOT = Path(__file__).resolve().parent.parent.parent
CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
SHELL = ROOT / "desktop" / "src-tauri" / "src"
KEYS = ROOT / "desktop" / "src-tauri" / "keys"
KEY_NAMES = ("update", "config")
NOT_OURS = {".git", ".venv", "node_modules", "target", "dist", "build", "models"} | {
    # What the tools write as they run. Python's compiled copy of this very file
    # holds the words it looks for, joined up.
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}
WORKFLOWS = ROOT / ".github" / "workflows"


def bundle() -> dict[str, object]:
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    assert isinstance(conf["bundle"], dict)
    return conf["bundle"]


# --- 1. Only Scout's key makes an update -------------------------------------


def test_the_updater_checks_the_version_that_was_signed() -> None:
    conf = json.loads(CONF.read_text(encoding="utf-8"))["plugins"]["updater"]

    assert conf["requireSignedVersion"] is True
    assert not conf["endpoints"], "the address is in the code, beside the key"
    assert not [name for name in conf if "dangerous" in name.lower()]
    assert "allowDowngrades" not in conf


def test_nothing_in_the_shell_gets_round_the_check() -> None:
    code = "\n".join(path.read_text(encoding="utf-8") for path in SHELL.glob("*.rs"))
    for way_round in ("version_comparator", "configure_client", "danger", "allow_downgrades"):
        assert way_round not in code, way_round
    assert re.findall(r'const SITE: &str = "(.+)"', code) == ["https://g-jarvis.github.io/Scout"]


def test_the_two_public_keys_are_public_keys_and_not_the_same() -> None:
    """Empty until somebody makes them, and then the app looks for nothing."""
    found = [(KEYS / f"{name}.pub").read_text(encoding="utf-8").strip() for name in KEY_NAMES]
    for key in filter(None, found):
        assert "public key" in base64.b64decode(key).decode("utf-8").splitlines()[0]
    assert not all(found) or found[0] != found[1]


def _holds_a_private_key(content: bytes) -> bool:
    """The signing tool writes a line that says so, as text or in base64."""
    says = b"encrypted " + b"secret key"
    # In base64 the words start at one of three offsets; whole groups are compared.
    coded = [base64.b64encode(b" " * pad + says)[4:-4] for pad in range(3)]
    return any(text in content for text in (says, *coded))


def test_no_private_key_is_in_the_repository() -> None:
    comment = b"untrusted comment: rsign encrypted " + b"secret key\nRWRT"
    assert _holds_a_private_key(comment)
    assert _holds_a_private_key(base64.b64encode(comment)), "this can find one"

    for folder, inside, names in os.walk(ROOT):
        inside[:] = [name for name in inside if name not in NOT_OURS]
        for name in names:
            assert not _holds_a_private_key((Path(folder) / name).read_bytes()), name


# --- 2. Nothing is installed without a click ----------------------------------


def test_the_webview_may_not_use_the_updater_itself() -> None:
    """It has two commands of Scout's own, which take a version and nothing else:
    not an address, a key or a file."""
    for path in (ROOT / "desktop" / "src-tauri" / "capabilities").glob("*.json"):
        assert "updater" not in path.read_text(encoding="utf-8"), path.name
    assert "plugin-updater" not in (ROOT / "desktop" / "package.json").read_text(encoding="utf-8")


def test_only_the_notice_installs() -> None:
    asks = [
        path.relative_to(ROOT / "desktop" / "src").as_posix()
        for path in (ROOT / "desktop" / "src").rglob("*.ts*")
        if ".install(" in path.read_text(encoding="utf-8") and ".test." not in path.name
    ]
    assert sorted(asks) == ["updates/UpdateNotice.tsx", "updates/updates.ts"]

    rust = (SHELL / "updates.rs").read_text(encoding="utf-8")
    looking = rust[rust.index("pub fn watch") : rust.index("async fn fetch")]
    for acts in ("download(", "download_and_install(", "install("):
        assert acts not in looking, acts


# --- 3. The keys are kept apart -----------------------------------------------


def _jobs(workflow: str) -> dict[str, str]:
    """Each job of a workflow, as text."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z-]+):$", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _job(name: str) -> str:
    return _jobs("release.yml")[name]


ALL_JOBS = [
    pytest.param(job, id=f"{workflow.name}:{name}")
    for workflow in sorted(WORKFLOWS.glob("*.yml"))
    for name, job in _jobs(workflow.name).items()
]


@pytest.mark.parametrize("job", ALL_JOBS)
def test_a_job_that_holds_a_key_runs_nobody_elses_code_and_publishes_nothing(job: str) -> None:
    if "secrets.TAURI" not in job and "secrets.CONFIG" not in job and "SIGNPATH_API" not in job:
        return
    assert "environment:" in job, "a secret any branch could read"
    assert ": write" not in job
    for line in job.splitlines():
        if "pnpm" in line and " install " in line:
            assert "--frozen-lockfile --ignore-scripts" in line
    for builds in ("uv sync", "uv run", "cargo", "tauri build", "pip install", "npx"):
        assert builds not in job, builds


@pytest.mark.parametrize("job", ALL_JOBS)
def test_no_secret_is_written_into_a_script(job: str) -> None:
    """Through the environment, where it is masked and cannot become a command."""
    for line in job.splitlines():
        if "secrets." in line:
            assert re.fullmatch(r"\s+[\w-]+: \$\{\{ secrets\.\w+ \}\}", line), line


def test_nothing_that_builds_may_sign() -> None:
    """The build runs what npm, PyPI and crates.io sent."""
    build = _job("build")
    for right in ("secrets.", "id-token", "attestations", "environment:"):
        assert right not in build, right


def test_a_person_lets_each_channel_have_it() -> None:
    publish = _job("publish")
    assert "--draft" in publish
    assert "--prerelease" in publish
    assert "required_reviewers" in _job("beta-gate")
    assert "environment: beta" in _job("beta")
    assert _job("pages").count("needs: beta") == 1

    promote = _jobs("promote.yml")
    assert "required_reviewers" in promote["check"]
    assert "Get-AuthenticodeSignature" in promote["check"], "stable is signed for Windows"
    assert "environment: stable" in promote["promote"]


# --- 4. What a release is can be checked ------------------------------------


def test_a_release_publishes_its_checksums() -> None:
    assert "SHA256SUMS" in _job("build"), "summed where it was built"
    sign = _job("sign")
    assert sign.index("sha256sum --check") < sign.index("signer sign"), "checked, then signed"
    assert sign.index("signer sign") < sign.index("sha256sum -- *"), "and summed again"
    publish = _job("publish")
    assert publish.index("sha256sum --check") < publish.index("gh release create")
    assert "release/*" in publish[publish.index("gh release create") :], "and attached"


def test_a_release_says_which_workflow_built_it() -> None:
    publish = _job("publish")
    assert publish.index("actions/attest-build-provenance@") < publish.index("gh release create")
    assert "id-token: write" in publish
    assert "attestations: write" in publish


def test_the_release_tells_the_user_how_to_check_it() -> None:
    notes = _job("publish")
    assert "Get-FileHash" in notes
    assert "gh attestation verify" in notes


def test_what_is_uploaded_is_where_the_publish_step_looks() -> None:
    """Several upload paths keep the folders below the one they share, so the
    installer would arrive six folders down from where `gh` looks for it."""
    upload = _job("build").split("name: Upload the build", 1)[1].split("- name:", 1)[0]
    assert re.findall(r"^ +path: (.+)$", upload, re.MULTILINE) == ["release/*"]


# --- 5. The installer never elevates ----------------------------------------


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


# --- 6. What else is downloaded is verified ---------------------------------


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
        lambda request, timeout=0, context=None: Response(),  # noqa: ARG005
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
