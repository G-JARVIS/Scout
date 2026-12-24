# Minimal stubs for comtypes, which ships no py.typed marker.
#
# Only what the system capabilities use: the COM context constant, and the
# object CoGetObject hands back, whose members are resolved at run time by COM
# itself and so cannot be described here.

from typing import Any

CLSCTX_ALL: int

class IUnknown:
    _iid_: Any
