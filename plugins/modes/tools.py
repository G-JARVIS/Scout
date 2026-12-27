"""The `modes` plugin: start a workspace mode, stop it, list them (T2.3).

Four lines each, like every other plugin here. Everything that matters --
reading the row, checking the steps, running them through the Guard, holding
the ceiling -- is `scout.modes`, which exists once and is reviewed once.

`stop_mode` is here rather than left out because the ceiling has to be
leaveable. A focus mode the user cannot get out of by voice is a mode that
makes Scout less useful than no mode at all, so the Guard never lets a
mode's allowed-tools list exclude this plugin.
"""

from __future__ import annotations

from scout.sdk import Context, Result


async def start_mode(ctx: Context, name: str, minutes: int | None = None) -> Result:
    """Start a workspace mode by name, for as long as the user said if they did."""
    started, message = await ctx.modes.start(name, minutes)
    if not started:
        # The message names the step that failed, or says there is no such
        # mode. Either way it is the sentence the user hears.
        return Result.failed(message, code="mode_incomplete")
    return Result.ok(message, mode=name)


async def stop_mode(ctx: Context) -> Result:
    """Leave the mode that is on. Nothing it opened is closed."""
    return Result.ok(await ctx.modes.stop())


async def list_modes(ctx: Context) -> Result:
    """Say which workspace modes exist and which one is on."""
    names = ctx.modes.names()
    if not names:
        return Result.ok("You have no modes yet.")
    active = ctx.modes.active
    listed = ", ".join(names)
    if active is None:
        return Result.ok(f"Your modes are {listed}. None is on.", modes=names)
    return Result.ok(f"Your modes are {listed}. {active} is on.", modes=names, active=active)
