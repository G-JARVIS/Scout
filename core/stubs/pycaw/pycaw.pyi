# Minimal stubs for pycaw: only the endpoint volume interface Scout uses.
#
# The COM interface's own methods (GetMasterVolumeLevelScalar and
# SetMasterVolumeLevelScalar) are resolved by comtypes at run time, so the
# pointer this returns is Any and the capability's calls carry a reason-coded
# ignore rather than a fiction about the signature.

from typing import Any

from comtypes import IUnknown

class IAudioEndpointVolume(IUnknown):
    _iid_: Any

class AudioUtilities:
    @staticmethod
    def GetSpeakers() -> Any: ...
