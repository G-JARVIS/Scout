"""Scout's own browser window (F20)."""

from scout.capabilities.browse.edge import launch_edge
from scout.capabilities.browse.session import BrowserSession

__all__ = ["BrowserSession", "launch_edge"]
