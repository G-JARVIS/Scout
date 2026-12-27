; An installer adds files and never takes one away, so whatever an older version
; of the core shipped and this one does not would stay, and be loaded (T2.57).
; Only the core's own folder: the user's data is beside it.
!macro NSIS_HOOK_PREINSTALL
  RMDir /r "$INSTDIR\core"
!macroend
