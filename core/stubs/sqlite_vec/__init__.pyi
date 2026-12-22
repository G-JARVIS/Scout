# Minimal stubs for sqlite-vec, which ships no py.typed marker.
#
# `load` takes any DB-API connection with extension loading enabled, which is
# why it is typed as `object` rather than tied to one driver.

def load(connection: object) -> None: ...
def loadable_path() -> str: ...
