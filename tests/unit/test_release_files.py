"""The files around an installer, and when a release may move on (T3.18, T3.20)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import check_remote_config
import sbom
from release_files import (
    CHANGELOG,
    NotReadyError,
    channels,
    check_promotable,
    main,
    manifest,
    notes,
)

NOW = datetime(2026, 12, 27, 12, tzinfo=UTC)


def a_release(tag: str, **changes: Any) -> dict[str, Any]:
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "published_at": (NOW - timedelta(days=8)).isoformat().replace("+00:00", "Z"),
        "assets": [{"name": "latest.json"}],
        **changes,
    }


# --- The manifest ------------------------------------------------------------


def test_the_manifest_points_at_this_repositorys_own_release() -> None:
    made = manifest(
        version="0.3.0",
        installer="Scout_0.3.0_x64-setup.exe",
        signature="c2lnbmVk\n",
        repository="G-JARVIS/Scout",
        what_changed="Better.",
    )

    assert made["version"] == "0.3.0"
    assert made["notes"] == "Better."
    assert made["platforms"] == {
        "windows-x86_64": {
            "signature": "c2lnbmVk",
            "url": "https://github.com/G-JARVIS/Scout/releases/download/v0.3.0/"
            "Scout_0.3.0_x64-setup.exe",
        }
    }


@pytest.mark.parametrize(
    ("version", "signature"), [("0.3", "x"), ("0.3.0-rc1", "x"), ("0.3.0", " ")]
)
def test_there_is_no_manifest_without_a_version_and_a_signature(
    version: str, signature: str
) -> None:
    with pytest.raises(NotReadyError):
        manifest(
            version=version, installer="x", signature=signature, repository="a/b", what_changed=""
        )


def test_a_version_the_changelog_does_not_name_cannot_be_released() -> None:
    text = "# Changelog\n\n## 0.3.1\n\n- Later.\n\n## 0.3.0\n\n- First.\n"

    assert notes("0.3.0", text) == "- First."
    assert notes("0.3.1", text) == "- Later."
    for version in ("0.3.2", "0.3.10"):
        with pytest.raises(NotReadyError):
            notes(version, text)


def test_the_changelog_can_be_read() -> None:
    assert notes("0.3.0", CHANGELOG.read_text(encoding="utf-8")).startswith("- ")


# --- What each channel offers -------------------------------------------------


def test_beta_is_offered_the_newest_and_stable_the_newest_promoted() -> None:
    releases = [
        a_release("v0.9.0"),
        a_release("v0.10.0"),
        a_release("v0.11.0", prerelease=True),
    ]
    assert channels(releases) == {"beta": "v0.11.0", "stable": "v0.10.0"}


def test_somebody_on_beta_is_never_behind_stable() -> None:
    releases = [a_release("v0.3.0", prerelease=True), a_release("v0.3.1")]
    assert channels(releases)["beta"] == "v0.3.1"


def test_a_release_that_was_withdrawn_is_offered_to_nobody() -> None:
    releases = [a_release("v0.3.0"), a_release("v0.3.1", draft=True)]
    assert channels(releases) == {"beta": "v0.3.0", "stable": "v0.3.0"}


def test_before_the_first_release_nothing_is_offered() -> None:
    assert channels([]) == {}
    assert channels([a_release("v0.3.0", prerelease=True)]) == {"beta": "v0.3.0"}
    assert channels([a_release("v0.2.0", assets=[]), a_release("nightly")]) == {}


# --- Beta to stable ------------------------------------------------------------


def test_a_clean_week_in_beta_can_be_promoted() -> None:
    check_promotable(a_release("v0.3.0", prerelease=True), NOW)


@pytest.mark.parametrize(
    "changes",
    [
        {"draft": True},
        {"prerelease": False},
        {"published_at": "2026-12-21T12:00:01Z"},
        {"assets": []},
    ],
)
def test_anything_else_cannot(changes: dict[str, Any]) -> None:
    with pytest.raises(NotReadyError):
        check_promotable(a_release("v0.3.0", **{"prerelease": True, **changes}), NOW)


def test_a_refusal_stops_the_workflow(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "release.json"
    path.write_text(json.dumps(a_release("v0.3.0", draft=True)), encoding="utf-8")

    assert main(["promotable", "--release", str(path)]) == 1
    assert capsys.readouterr().err.startswith("::error::")


# --- The bill of materials -------------------------------------------------------


def test_every_package_is_named_once_by_an_address_others_can_look_up() -> None:
    node = json.dumps(
        [
            {
                "name": "desktop",
                "dependencies": {
                    "react-dom": {
                        "version": "19.0.0",
                        "dependencies": {"@scope/thing": {"version": "1.0.0"}},
                    }
                },
            }
        ]
    )
    rust = (
        "scout-desktop v0.0.1 (C:\\work)\nserde v1.0.0\nserde v1.0.0 (*)\nmac v2.0.0 (proc-macro)\n"
    )
    made = sbom.document(
        "0.3.0",
        [
            *sbom.python_packages("# by uv\n-e ./core\nHttpx==0.28.1 ; sys_platform == 'win32'\n"),
            *sbom.node_packages(node),
            *sbom.rust_packages(rust),
        ],
    )

    assert [entry["externalRefs"][0]["referenceLocator"] for entry in made["packages"][1:]] == [
        "pkg:cargo/mac@2.0.0",
        "pkg:cargo/serde@1.0.0",
        "pkg:npm/%40scope/thing@1.0.0",
        "pkg:npm/react-dom@19.0.0",
        "pkg:pypi/httpx@0.28.1",
    ]
    assert made["spdxVersion"] == "SPDX-2.3"
    assert len(made["relationships"]) == len(made["packages"])


def test_a_list_that_came_out_empty_is_an_error() -> None:
    with pytest.raises(ValueError, match="npm"):
        sbom.document("0.3.0", [("pypi", "a", "1"), ("cargo", "b", "1")])


# --- The remote config, before it is signed -----------------------------------------


def test_the_committed_remote_config_can_be_signed() -> None:
    assert check_remote_config.main([]) == 0


@pytest.mark.parametrize(
    "fields",
    [
        {"flag": {}},
        {"flags": {"sugestions": False}},
        {"disabled_plugins": [{"id": "flies"}]},
        {"minimum_version": "99.0.0"},
        {"serial": 4},
        {"serial": "5"},
    ],
)
def test_a_mistake_that_the_app_would_ignore_is_an_error_here(fields: dict[str, Any]) -> None:
    good: dict[str, Any] = {"serial": 5, "disabled_plugins": [{"id": "files"}]}
    signed = json.dumps({"serial": 4})

    assert check_remote_config.problems(json.dumps(good), signed, {"files"}) == []
    assert check_remote_config.problems(json.dumps({**good, **fields}), signed, {"files"})
