"""Keeping what the user says on this laptop (F22, T3.14).

One switch, `settings.offline`, in place of three settings somebody would have to
know about. While it is on, the model is the one in Ollama, speech is transcribed
here, and there is no cloud provider for either to fall back on. It lies over the
user's own choices rather than replacing them, so turning it off brings back
exactly what was there.

It is about the user's words and not about the network: "open YouTube" still opens
YouTube, and the screen says so.
"""

from __future__ import annotations

import ctypes
from typing import Final

from scout.brain import OLLAMA_URL, ProviderError, find_model, is_this_laptop, use_ollama
from scout.log import get_logger
from scout.store import Connection
from scout.store.repositories import Store

__all__ = ["ENOUGH_GB", "installed_memory", "prepare"]

log = get_logger(__name__)

ENOUGH_GB: Final = 16
"""The design spec keeps a local model to laptops with this much memory."""


def installed_memory() -> int | None:
    """The memory in this laptop in GB, or None when Windows does not say.

    What is installed rather than what is usable: a 16 GB laptop has a little
    under 16 to give, and would be told that it is too small.
    """
    kilobytes = ctypes.c_ulonglong()
    if not ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kilobytes)):
        return None
    return round(kilobytes.value / 1024 / 1024)


async def prepare(connection: Connection) -> str | None:
    """Find the model to use and write it down, before the switch is turned on.

    Returns:
        A warning for the user, who may go on; or None when there is none.

    Raises:
        ProviderError: It cannot be turned on, and nothing was changed. The message
            says what to do about it.
    """
    row = Store(connection).providers.of_kind("ollama")
    url = (None if row is None else row.base_url) or OLLAMA_URL
    if not is_this_laptop(url):
        raise ProviderError("Ollama is set to use another computer, so this would not be offline.")
    model = await find_model(url, None if row is None else row.model)
    use_ollama(connection, model)

    gigabytes = installed_memory()
    log.info("offline.ready", model=model, memory_gb=gigabytes)
    if gigabytes is not None and gigabytes < ENOUGH_GB:
        return (
            f"This laptop has {gigabytes} GB of memory. A model on it needs about {ENOUGH_GB}, "
            "so answers may be slow or fail."
        )
    return None
