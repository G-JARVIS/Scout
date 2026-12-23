"""The router's 20 ms budget (T1.12).

`03-command-pipeline.md` §7 gives the rule router under 20 ms, and the task
asks for 200 patterns. That number is the point: the router compares the
transcript against **every** phrase of every loaded plugin, so its cost grows
with how many plugins are installed, and a design that is fine with three
plugins can be unusable with twenty.

Timing in a test is timing on whatever machine CI gave us, so these are written
to fail only on a real regression: the median of many runs against a ceiling,
not one run against a tight bound.
"""

from __future__ import annotations

import time
from statistics import median

import pytest

from scout.router import Rule, RuleRouter
from scout.timing import BUDGETS, Stage

PATTERN_COUNT = 200
RUNS = 50

#: The sentences timed. The worst case for this matcher is a sentence that
#: starts matching many phrases and then fails late, so the list includes a
#: command that routes, one that nearly routes, and one that matches nothing.
SENTENCES = [
    "open chrome",
    "set volume to thirty",
    "could you please open the chrome browser for me",
    "what is the capital of france and also what time is it in tokyo",
    "chrome kholo",
]


def many_rules(count: int = PATTERN_COUNT) -> list[Rule]:
    """A plugin set of about the size the task asks about.

    Shaped like real manifests — a few phrases per tool, some with slots, some
    without, in both languages — because a list of 200 copies of one phrase
    would measure the wrong thing.
    """
    shapes = [
        ("open {name}", {"name": {"type": "string"}}),
        ("launch {name}", {"name": {"type": "string"}}),
        ("{name} kholo", {"name": {"type": "string"}}),
        ("search for {query} in {name}", {"query": {"type": "string"}, "name": {"type": "string"}}),
        ("set {name} to {percent}", {"name": {"type": "string"}, "percent": {"type": "integer"}}),
        ("show me the {name} window", {"name": {"type": "string"}}),
        ("close every {name} i have open", {"name": {"type": "string"}}),
        ("lock the screen", {}),
    ]
    rules: list[Rule] = []
    index = 0
    while len(rules) < count:
        phrase, params = shapes[index % len(shapes)]
        suffix = index // len(shapes)
        rules.append(
            Rule(
                plugin=f"plugin{suffix}",
                tool=f"tool{index}",
                # The first plugin declares the phrase as written; later ones
                # get a distinguishing word, because two plugins with the same
                # phrase would be a tie and the router would refuse both.
                phrase=phrase if suffix == 0 else f"{phrase} {suffix}",
                params=params,
            )
        )
        index += 1
    return rules[:count]


@pytest.fixture(scope="module")
def big_router() -> RuleRouter:
    return RuleRouter(many_rules())


def test_the_pattern_set_is_the_size_claimed(big_router: RuleRouter) -> None:
    assert len(big_router.rules) == PATTERN_COUNT


def test_two_hundred_patterns_route_inside_the_budget(
    big_router: RuleRouter, record_property: pytest.FixtureRequest
) -> None:
    """`03-command-pipeline.md` §7: the rule router, under 20 ms."""
    ceiling = BUDGETS[Stage.ROUTE].ceiling_ms

    timings: list[float] = []
    for _ in range(RUNS):
        for sentence in SENTENCES:
            started = time.perf_counter()
            big_router.route(sentence)
            timings.append((time.perf_counter() - started) * 1000)

    middle = median(timings)
    worst = max(timings)
    record_property("route_median_ms", round(middle, 3))  # type: ignore[operator]
    record_property("route_worst_ms", round(worst, 3))  # type: ignore[operator]

    assert middle < ceiling, f"median {middle:.1f} ms against a {ceiling} ms budget"
    # The worst single run is allowed more room: a test machine is a shared
    # machine, and one slow run is scheduling, not the router.
    assert worst < ceiling * 3, f"worst {worst:.1f} ms against a {ceiling} ms budget"


def test_the_cost_grows_with_the_phrase_count_not_the_sentence(
    record_property: pytest.FixtureRequest,
) -> None:
    """What to expect as plugins are added.

    Doubling the phrases roughly doubles the work, because every phrase is
    tried. This is the measurement that says when the linear scan has to
    become an index, and it is deliberately loose: it asserts the shape of the
    growth, not a ratio a busy machine would break.
    """
    sentence = "could you please open the chrome browser for me"

    def elapsed(count: int) -> float:
        router = RuleRouter(many_rules(count))
        timings: list[float] = []
        for _ in range(RUNS):
            started = time.perf_counter()
            router.route(sentence)
            timings.append((time.perf_counter() - started) * 1000)
        return median(timings)

    small = elapsed(50)
    large = elapsed(400)
    record_property("route_50_ms", round(small, 3))  # type: ignore[operator]
    record_property("route_400_ms", round(large, 3))  # type: ignore[operator]

    assert large > small, "more phrases should cost more; the scan is linear"
    assert large < small * 40, f"{small:.2f} ms to {large:.2f} ms is worse than linear"


def test_a_sentence_nobody_has_a_phrase_for_is_not_the_slow_case(
    big_router: RuleRouter,
) -> None:
    """Most of what people say takes the brain route, so the no-match path is
    the one that runs most often. It must not be the expensive one."""
    ceiling = BUDGETS[Stage.ROUTE].ceiling_ms

    started = time.perf_counter()
    for _ in range(RUNS):
        big_router.route("tell me something interesting about the history of rome")
    average = (time.perf_counter() - started) * 1000 / RUNS

    assert average < ceiling
