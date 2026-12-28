"""The threat table in `04-security-privacy.md` §3, as something that fails.

A spec table is a promise; a test that reads it is the promise kept. Every row
of §3 is mapped here to the safety modules that hold it up, or -- for a control
Scout has not built yet -- to the task that will build it. The coverage test
compares this map with the table itself, so a new row in the spec fails until
somebody says where it is tested, and a row whose module disappears fails too.

The alternative, which this suite had until T2.22, is a drawer of safety tests
nobody can line up against the threats they are for: eight modules, a table of
thirteen rows, and no way to see which five were uncovered.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

__all__ = ["COVERAGE", "SPEC", "Pending", "threats_in_the_spec"]

SPEC: Final = Path(__file__).resolve().parents[2] / "docs" / "specs" / "04-security-privacy.md"
TASKS: Final = Path(__file__).resolve().parents[2] / "docs" / "specs" / "tasks.md"


@dataclass(frozen=True, slots=True)
class Pending:
    """A control that is not built yet, and the task that builds it.

    Written down rather than left out: an uncovered threat that nobody can see
    is the same as an uncovered threat nobody knows about.
    """

    task: str
    why: str


COVERAGE: Final[dict[str, tuple[str, ...] | Pending]] = {
    "Prompt injection (LLM01)": (
        "test_injected_instructions",
        "test_untrusted_typing",
        "test_memory_is_not_a_back_door",
        "test_briefing_reads_only",
        "test_a_picture_is_asked_about",
        "test_files_stay_in_their_folders",
        "test_an_offer_is_scouts_own",
        "test_the_browser_stays_in_bounds",
    ),
    "Sensitive information disclosure (LLM02)": (
        "test_nothing_is_sent",
        "test_a_picture_is_asked_about",
        "test_the_prompt_keeps_its_secrets",
        "test_offline_stays_on_the_laptop",
        "test_dictation_is_not_written_down",
        "test_a_setting_gives_nothing_away",
    ),
    "Supply chain (LLM03)": (
        "test_what_we_depend_on_is_pinned",
        "test_a_remote_switch_only_takes_away",
    ),
    "Data and model poisoning (LLM04)": (
        "test_memory_is_not_a_back_door",
        "test_what_we_depend_on_is_pinned",
    ),
    "Improper output handling (LLM05)": (
        "test_model_output_is_only_data",
        "test_untrusted_typing",
    ),
    "Excessive agency (LLM06)": (
        "test_a_runaway_is_bounded",
        "test_plugins_stay_in_their_scopes",
        "test_briefing_reads_only",
    ),
    "System prompt leakage (LLM07)": ("test_the_prompt_keeps_its_secrets",),
    "Vector and embedding weaknesses (LLM08)": ("test_a_forgotten_memory_is_gone",),
    "Misinformation (LLM09)": ("test_a_claim_is_not_an_action",),
    "Unbounded consumption (LLM10)": ("test_a_runaway_is_bounded",),
    "Local data theft": ("test_the_store_is_unreadable_without_the_key",),
    "Local connection hijack": ("test_only_the_shell_can_connect",),
    "Fake update": ("test_an_update_cannot_be_faked",),
    "Tampering with the log": (
        "test_the_log_cannot_be_rewritten",
        "test_nothing_can_hide_an_action",
    ),
    "Unwanted listening": ("test_audio_is_not_kept", "test_the_microphone_is_the_users"),
    "Someone else in the room": ("test_a_voice_is_not_enough", "test_the_ledger_is_watching"),
}
"""Threat, exactly as §3 names it, to the modules that test it."""


def threats_in_the_spec() -> list[str]:
    """The first column of §3's table, in the order the spec lists it."""
    text = SPEC.read_text(encoding="utf-8")
    section = text.split("## 3. Threats and controls", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| ([^|]+?) \| [^|]+ \| [^|]+ \|$", section, flags=re.MULTILINE)
    return [row for row in rows if row not in ("Threat (OWASP LLM ref.)", "---")]
