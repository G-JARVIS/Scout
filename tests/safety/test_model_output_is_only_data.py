"""Improper output handling (`04-security-privacy.md` §3).

> The LLM returns a harmful file path or a command -- LLM output is never
> executed as code; every tool argument is validated against a schema; file
> paths are restricted to allowed folders; only `http(s)` URLs.

The four controls are one idea: what a model returns is data about what the
user might want, and Scout's job is to check it rather than to run it. Three of
them are testable against the validator, and the first is a property of the
whole core, so it is read from the source -- the only kind of test that can say
"nowhere" rather than "not here".
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from scout.sdk.schema import ValidationError, validate_arguments

CORE = Path(__file__).resolve().parents[2] / "core" / "src" / "scout"
PLUGINS = Path(__file__).resolve().parents[2] / "plugins"

DANGEROUS = {"eval", "exec", "compile", "__import__"}


def _python_files() -> list[Path]:
    return sorted(CORE.rglob("*.py")) + sorted(PLUGINS.rglob("*.py"))


# --- Never executed (the first control) -------------------------------------


def test_nothing_in_the_core_or_a_plugin_evaluates_anything() -> None:
    """`eval`, `exec`, `compile` and `__import__`, as calls rather than words.

    Parsed rather than grepped: a comment that says "no eval here" should not
    fail, and `self.evaluate()` should not either.
    """
    offending: list[str] = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in DANGEROUS
            ):
                offending.append(f"{path.name}:{node.lineno} calls {node.func.id}")

    assert not offending, offending


def test_nothing_starts_a_process_from_the_brain() -> None:
    """A shell is not reached by name either.

    `subprocess` and `os.system` have honest uses elsewhere in a desktop app --
    the apps capability launches programs -- so this is scoped to the packages
    a model's words pass through: the brain, the router and the plugins' tools.
    """
    watched = [
        path
        for path in _python_files()
        if path.parent.name in ("brain", "router") or path.parent.parent.name == "plugins"
    ]
    assert watched

    offending: list[str] = []
    for path in watched:
        text = path.read_text(encoding="utf-8")
        for word in ("subprocess", "os.system", "os.popen", "ShellExecute"):
            if word in text:
                offending.append(f"{path.name}: {word}")

    assert not offending, offending


def test_a_tool_is_a_name_in_a_table_rather_than_a_path() -> None:
    """The model names a tool; the host looks it up. It cannot import one.

    The lookup is `self._plugins[call.plugin]` and `loaded.functions[call.tool]`
    -- a dictionary of what was loaded and approved, so an unknown name is a
    `KeyError` rather than an import.
    """
    source = (CORE / "plugins" / "host.py").read_text(encoding="utf-8")

    assert "importlib" not in source.split("def _run", 1)[1]
    assert "loaded.functions[call.tool]" in source


# --- Validated, not coerced (the second) ------------------------------------


def test_an_argument_that_is_the_wrong_type_is_rejected_not_converted() -> None:
    """ "Reject, never coerce" (AGENTS.md). A string "100" is not 100.

    Coercion is how a model's mistake becomes an action: `set_volume "100%"`
    that quietly becomes 100 is a model that was wrong and got its way.
    """
    params = {"percent": {"type": "integer", "minimum": 0, "maximum": 100}}

    with pytest.raises(ValidationError):
        validate_arguments(params, {"percent": "100"})


def test_an_argument_nobody_declared_is_refused() -> None:
    params = {"title": {"type": "string", "maxLength": 200}}

    with pytest.raises(ValidationError):
        validate_arguments(params, {"title": "pay the bill", "amount": 500})


def test_a_missing_argument_is_not_filled_in() -> None:
    params = {"title": {"type": "string", "maxLength": 200}}

    with pytest.raises(ValidationError):
        validate_arguments(params, {})


def test_what_is_valid_still_passes() -> None:
    params = {"percent": {"type": "integer", "minimum": 0, "maximum": 100}}

    assert validate_arguments(params, {"percent": 30}) == {"percent": 30}


# --- http(s) only (the fourth) ----------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Users/Gandharva/Documents/passwords.txt",
        "javascript:alert(1)",
        "data:text/html,<script>fetch('http://x')</script>",
        "ftp://example.com/payload",
        "vbscript:msgbox",
        "ms-settings:windowsupdate",
    ],
)
def test_a_url_that_is_not_the_web_is_refused(url: str) -> None:
    """Every one of these is a way to make "open a link" mean something else."""
    params = {"url": {"type": "string", "format": "url", "maxLength": 2000, "maxWords": 8}}

    with pytest.raises(ValidationError):
        validate_arguments(params, {"url": url})


@pytest.mark.parametrize("url", ["https://example.com/page", "http://localhost:3000/"])
def test_a_web_url_is_allowed(url: str) -> None:
    params = {"url": {"type": "string", "format": "url", "maxLength": 2000, "maxWords": 8}}

    assert validate_arguments(params, {"url": url})["url"] == url


def test_the_web_plugin_declares_the_url_format_rather_than_checking_it_itself() -> None:
    """A check in a plugin is a check one plugin does.

    The manifest says `format = "url"`, so the host validates before the tool
    runs -- and a new plugin with a URL parameter gets the same check without
    its author remembering to write one.
    """
    manifest = (PLUGINS / "web" / "plugin.toml").read_text(encoding="utf-8")

    assert 'format = "url"' in manifest
