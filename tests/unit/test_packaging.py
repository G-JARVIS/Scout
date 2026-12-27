"""What a release ships, checked without building one (T2.24).

A real installer takes fifteen minutes and three toolchains to produce, so what
these tests check is the part that breaks silently: the spec, the bundle
configuration and the workflow saying the same thing as each other and as the
code that reads them. Every assertion here is something that would otherwise
only show up as "the installer installs a shell with nothing behind it".
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from scout.autostart import SHELL_EXE

ROOT = Path(__file__).resolve().parent.parent.parent
SPEC = ROOT / "packaging" / "scout-core.spec"
CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
BUNDLE_CONF = ROOT / "desktop" / "src-tauri" / "tauri.bundle.conf.json"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
SIDECAR = ROOT / "desktop" / "src-tauri" / "src" / "sidecar.rs"


@pytest.fixture
def spec() -> str:
    return SPEC.read_text(encoding="utf-8")


@pytest.fixture
def bundle() -> dict[str, Any]:
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    assert isinstance(conf["bundle"], dict)
    return conf["bundle"]


@pytest.fixture
def release_bundle() -> dict[str, object]:
    conf = json.loads(BUNDLE_CONF.read_text(encoding="utf-8"))
    assert isinstance(conf["bundle"], dict)
    return conf["bundle"]


@pytest.fixture
def release() -> str:
    return RELEASE.read_text(encoding="utf-8")


# --- The core executable ----------------------------------------------------


def test_the_spec_builds_the_module_the_core_is_started_as(spec: str) -> None:
    """`python -m scout` and the executable must be the same program."""
    assert "__main__.py" in spec
    assert (ROOT / "core" / "src" / "scout" / "__main__.py").is_file()


def test_the_registry_travels_with_the_executable(spec: str) -> None:
    """Onboarding downloads the weights from `models.toml`.

    Without it an installed Scout has no speech model and no way to get one.
    `scout.models.registry_file` finds it wherever the build put it: beside the
    executable, in the bundle through `sys._MEIPASS`, or at the root of a
    checkout.
    """
    assert 'ROOT / "models.toml"' in spec
    assert (ROOT / "models.toml").is_file()


def test_the_weights_themselves_are_not_bundled(spec: str) -> None:
    """215 MB of models in the installer would be 215 MB in every update."""
    for weights in (".onnx", ".onnx.json", "ggml", "model.safetensors"):
        assert weights not in spec


def test_the_executable_never_asks_to_be_elevated(spec: str) -> None:
    """`04-security-privacy.md` §2: Scout never runs as administrator.

    In the manifest as well as in the code, because a manifest that asks is a
    prompt the user sees before any of Scout's own code runs.
    """
    assert "uac_admin=False" in spec
    assert "uac_uiaccess=False" in spec


def test_the_shipped_plugins_are_collected(spec: str) -> None:
    """They are imported by name at run time, so nothing finds them for us.

    File by file, because PyInstaller silently leaves a bare directory out of
    `datas` -- the first build of this shipped a core with no plugins and no
    warning.
    """
    assert '(ROOT / "plugins").iterdir()' in spec
    assert "rglob" in spec
    assert '"tests" not in path.parts' in spec
    # Keyed on the file that actually marks a plugin folder, checked against
    # the folders themselves so a rename breaks here and not in a release.
    assert '"plugin.toml"' in spec
    shipped = [folder for folder in (ROOT / "plugins").iterdir() if folder.is_dir()]
    assert shipped, "there are no plugin folders to collect"
    for folder in shipped:
        assert (folder / "plugin.toml").is_file(), folder.name


def test_the_vector_extension_travels_with_the_executable(spec: str) -> None:
    """SQLite loads it by path, so no import leads PyInstaller to it. The first
    builds shipped without it, and a core that cannot open its store exits
    before it has said anything (T2.55)."""
    assert 'collect_dynamic_libs("sqlite_vec")' in spec
    assert "binaries=binaries" in spec


def test_the_files_beside_the_code_travel_with_it(spec: str) -> None:
    """PyInstaller follows imports, and nothing imports a data file.

    The schema is the one that stops the core: with no SQL files there is
    nothing to apply, so the database opens empty and the first query fails.
    """
    assert "PACKAGE.rglob" in spec
    assert '{".py", ".pyc", ".typed"}' in spec
    assert list((ROOT / "core" / "src" / "scout" / "store" / "migrations").glob("*.sql"))
    assert 'collect_data_files("piper_tts", includes=["espeak-ng-data/**"])' in spec


def test_a_plugin_may_import_any_of_scout(spec: str) -> None:
    """Plugins are loaded by path, so PyInstaller never reads their imports. A
    module only a plugin uses was left out, and dictation did not load."""
    assert 'collect_submodules("scout")' in spec

    # It walks packages, and passes over a folder that is not one in silence.
    folders = {path.parent for path in (ROOT / "core" / "src" / "scout").rglob("*.py")}
    assert [folder.name for folder in folders if not (folder / "__init__.py").is_file()] == []


def test_the_build_is_a_folder_not_a_single_file(spec: str) -> None:
    """A one-file build unpacks itself on every start.

    §2 gives wake-to-reply two seconds; unpacking the speech stack takes longer
    than that on a cold disk.
    """
    assert "COLLECT(" in spec
    assert "exclude_binaries=True" in spec


# --- The installer ----------------------------------------------------------


def test_the_installer_needs_no_administrator(bundle: dict[str, object]) -> None:
    """§11, and the same rule as above: a per-user install, in the profile."""
    windows = bundle["windows"]
    assert isinstance(windows, dict)
    nsis = windows["nsis"]
    assert isinstance(nsis, dict)
    assert nsis["installMode"] == "currentUser"


def test_the_installer_carries_the_core(release_bundle: dict[str, object]) -> None:
    resources = release_bundle["resources"]
    assert isinstance(resources, dict)
    assert resources == {"../../dist/scout-core": "core"}


def test_the_base_config_points_at_nothing_that_has_to_be_built_first(
    bundle: dict[str, object],
) -> None:
    """Tauri's build script checks every resource path when the crate is
    *compiled*, not when it is bundled. With `bundle.resources` in the base
    config, `cargo clippy` failed in CI -- where nothing builds the core -- so a
    check that has nothing to do with packaging could only pass on a machine
    that was making a release. The one setting that needs the core on disk
    lives in `tauri.bundle.conf.json` and is merged in by the release workflow.
    """
    assert "resources" not in bundle


def test_the_release_merges_the_bundle_config_in(release: str) -> None:
    """The other half of it: a setting nobody merges is a setting that does
    nothing, and the installer would ship with no core at all."""
    assert "--config src-tauri/tauri.bundle.conf.json" in release
    merge_at = release.index("tauri.bundle.conf.json")
    core_at = release.index("scripts/build_core.py")
    assert core_at < merge_at, "the core must exist before the path is checked"


def test_the_bundle_config_carries_nothing_else(release_bundle: dict[str, object]) -> None:
    """A release-only override is a place for settings to hide: a release built
    from different values than the ones CI checks is worse than no override at
    all. Only the resource, and only because of where it points."""
    assert set(release_bundle) == {"resources"}


def test_the_shell_looks_where_the_installer_puts_it() -> None:
    """The one place these two could disagree without anything failing."""
    source = SIDECAR.read_text(encoding="utf-8")
    assert 'join("core").join("scout-core.exe")' in source


def test_the_shell_s_name_is_the_one_the_logon_entry_starts() -> None:
    """The installer names the executable after the crate unless told otherwise,
    and a logon entry pointing at any other name starts nothing."""
    cargo = (ROOT / "desktop" / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
    crate = re.search(r'^name = "(.+)"', cargo, re.M)
    assert crate is not None
    assert "[[bin]]" not in cargo
    assert "mainBinaryName" not in json.loads(CONF.read_text(encoding="utf-8"))
    assert f"{crate.group(1)}.exe" == SHELL_EXE


# --- The release workflow ---------------------------------------------------


def test_the_release_runs_the_core_before_it_ships_it(release: str) -> None:
    """Files being in the folder is not the same as the core loading them, and
    only a run can tell the two apart."""
    built_at = release.index("scripts/build_core.py")
    smoke_at = release.index("scripts/smoke_core.py")
    bundle_at = release.index("tauri build")
    assert built_at < smoke_at < bundle_at


def test_the_release_builds_the_core_before_the_installer(release: str) -> None:
    core_at = release.index("scripts/build_core.py")
    bundle_at = release.index("tauri build")
    assert core_at < bundle_at, "the bundle would have no core to copy"


def test_the_release_is_a_draft(release: str) -> None:
    """A person installs it on a clean account and walks §12 before anybody else is
    handed the link."""
    assert "--draft" in release


@pytest.mark.parametrize(
    "workflow", sorted(RELEASE.parent.glob("*.yml")), ids=lambda path: path.name
)
def test_every_action_is_pinned_to_a_digest(workflow: Path) -> None:
    for line in workflow.read_text(encoding="utf-8").splitlines():
        if "uses:" in line and "./." not in line:
            assert re.search(r"@[0-9a-f]{40}\b", line), line.strip()


def test_an_update_leaves_nothing_of_the_old_core(bundle: dict[str, Any]) -> None:
    """The installer only adds files. A plugin's file that the next version does not
    have would stay, and make that plugin look like one somebody had edited."""
    hooks = (CONF.parent / bundle["windows"]["nsis"]["installerHooks"]).read_text(encoding="utf-8")
    assert re.findall(r"^\s*(?:RMDir|Delete)\b.*$", hooks, re.M) == ['  RMDir /r "$INSTDIR\\core"']
    assert "NSIS_HOOK_PREINSTALL" in hooks


def test_the_build_knows_its_own_plugins(spec: str) -> None:
    """T2.57: worked out by the function that will compare them, over what is carried."""
    assert "PluginRegistry.folder_checksum" in spec
    assert 'frozenset({"tests"})' in spec
    assert 'hiddenimports.append("scout_shipped")' in spec


def test_the_version_is_the_tag_and_all_three_manifests_agree(release: str) -> None:
    """Checked here as well as in the workflow, because the workflow only runs
    on a tag: by then the mismatch has already been tagged."""
    assert "version mismatch" in release
    core = re.search(
        r'^version = "(.+)"', (ROOT / "core" / "pyproject.toml").read_text(encoding="utf-8"), re.M
    )
    shell = json.loads((ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))["version"]
    installer = json.loads(CONF.read_text(encoding="utf-8"))["version"]
    assert core is not None
    assert core.group(1) == shell == installer, "the version numbers have drifted"
