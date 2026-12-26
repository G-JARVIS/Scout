"""The `system` plugin: volume, brightness, media, lock, power (T1.23).

`F7-system-controls.md`. The split between T1 and T3 is the point of this
feature, and the plugin does not implement it: the tier is declared in the
manifest and the Guard enforces it. What is here is the undo data, because
only this code knows what the volume was a moment ago.
"""

from __future__ import annotations

from scout.capabilities.system import CapabilityError, clamp
from scout.sdk import Context, Result

DEFAULT_DELAY: int = 0
"""`F7-system-controls.md` §5 allows 0 to 60 seconds; a command with no number
in it means now."""


async def set_volume(ctx: Context, percent: int | None = None, step: int | None = None) -> Result:
    """Set the output volume to a percentage, or move it by a step.

    Two ways in because people say it two ways. "Volume 30" is a level; "turn
    the volume down" is a step from wherever it is now, and the phrase carries
    the step rather than the level (T2.42). One or the other, never both.
    """
    if percent is None and step is None:
        return Result.failed("Say a level, like volume thirty, or up or down", code="no_level")
    if percent is not None and step is not None:
        return Result.failed("That is a level and a step at once", code="two_ways")

    try:
        before = await ctx.audio.volume()
    except CapabilityError as error:
        return Result.failed(str(error), code="no_device")

    asked = percent if percent is not None else before + (step or 0)
    wanted = clamp(asked)
    try:
        await ctx.audio.set_volume(wanted)
    except CapabilityError as error:
        return Result.failed(str(error), code="no_device")

    # F7 §4.5: out of range is clamped, and the user is told what happened
    # rather than being left to wonder why 500 became 100.
    if wanted != asked:
        edge = "as loud as it goes" if wanted > 0 else "off"
        return Result.reversible(f"Volume is {edge}", undo={"percent": before})
    return Result.reversible(f"Volume set to {wanted} percent", undo={"percent": before})


async def set_brightness(
    ctx: Context, percent: int | None = None, step: int | None = None
) -> Result:
    """Set screen brightness to a percentage, or move it by a step.

    A level or a step, like the volume: `F7-system-controls.md` §5 gives both
    for both, and "turn the brightness down" is the way people say it.
    """
    if percent is None and step is None:
        return Result.failed("Say a level, like brightness fifty, or up or down", code="no_level")
    if percent is not None and step is not None:
        return Result.failed("That is a level and a step at once", code="two_ways")

    try:
        before = await ctx.display.brightness()
    except CapabilityError as error:
        return Result.failed(str(error), code="no_control")

    wanted = clamp(percent if percent is not None else before + (step or 0))
    try:
        await ctx.display.set_brightness(wanted)
    except CapabilityError as error:
        return Result.failed(str(error), code="no_control")
    return Result.reversible(f"Brightness set to {wanted} percent", undo={"percent": before})


async def media_key(ctx: Context, key: str) -> Result:
    """Play, pause, skip or stop whatever is playing."""
    try:
        await ctx.media.press(key)
    except CapabilityError as error:
        return Result.failed(str(error), code="bad_key")
    return Result.ok(_said_for(key))


async def lock_screen(ctx: Context) -> Result:
    """Lock the screen."""
    try:
        await ctx.power.lock()
    except CapabilityError as error:
        return Result.failed(str(error), code="refused")
    return Result.ok("Locking the screen")


async def shutdown(ctx: Context, delay_seconds: int = DEFAULT_DELAY) -> Result:
    """Shut the computer down."""
    try:
        await ctx.power.shutdown(delay_seconds)
    except CapabilityError as error:
        return Result.failed(str(error), code="refused")
    return Result.ok("Shutting down")


async def restart(ctx: Context, delay_seconds: int = DEFAULT_DELAY) -> Result:
    """Restart the computer."""
    try:
        await ctx.power.restart(delay_seconds)
    except CapabilityError as error:
        return Result.failed(str(error), code="refused")
    return Result.ok("Restarting")


def _said_for(key: str) -> str:
    return {
        "play_pause": "Done",
        "next": "Next track",
        "previous": "Previous track",
        "stop": "Stopped",
    }.get(key, "Done")
