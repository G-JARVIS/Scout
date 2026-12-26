# How the core becomes one executable the installer can ship (T2.41, T2.24).
#
# A PyInstaller spec rather than a command line, because three of the decisions
# here need explaining and a command line has nowhere to explain them:
#
# 1. **A folder, not a single file.** One-file builds unpack themselves into a
#    temporary directory on every start; with onnxruntime and the speech stack
#    that is hundreds of megabytes of extraction before Scout can answer, every
#    time. `07-quality.md` section 2 gives the whole wake-to-reply path two
#    seconds, so the core starts from a folder the installer wrote once.
# 2. **`models.toml` travels with it.** It is the list of weights and their
#    digests, and the core reads it during onboarding to download them
#    (`scout.models.registry_file`). It is not weights, so it is small.
# 3. **Plugins are imported by name at run time**, so PyInstaller cannot see
#    them. Each shipped plugin's module is named here; a plugin that is missing
#    from this list is a plugin an installed Scout does not have.
#
# Build it from the repository root:
#
#     uv run --project core pyinstaller packaging/scout-core.spec --noconfirm
#
# which leaves `dist/scout-core/scout-core.exe` for the installer to pick up.

from pathlib import Path

ROOT = Path(SPECPATH).parent

# The weights registry. PyInstaller puts it in the build's `_internal` folder,
# which `scout.models.registry_file` finds through `sys._MEIPASS` -- it checks
# beside the executable first, then the bundle, then the checkout, so the same
# core works built, installed or run from source.
datas = [(str(ROOT / "models.toml"), ".")]

# Every shipped plugin, plus the modules the core reaches by name.
hiddenimports = [
    "scout.plugins.host",
    "sqlcipher3",
    "sqlite_vec",
]
for plugin in sorted((ROOT / "plugins").iterdir()):
    # A plugin folder is a `plugin.toml` and a `tools.py` beside it
    # (`PluginHost.load`), not a `main.py`: keying on the wrong name is how the
    # first build of this collected nothing.
    if not (plugin / "plugin.toml").is_file():
        continue
    # File by file, not the folder: PyInstaller leaves a bare directory out of
    # `datas` without saying so, which is how the first build of this shipped a
    # core with no plugins at all. Their tests stay behind.
    for path in sorted(plugin.rglob("*")):
        if path.is_file() and "tests" not in path.parts and "__pycache__" not in path.parts:
            datas.append((str(path), str(Path("plugins") / path.relative_to(ROOT / "plugins").parent)))

analysis = Analysis(
    [str(ROOT / "core" / "src" / "scout" / "__main__.py")],
    pathex=[str(ROOT / "core" / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # Nothing that draws a window: the shell is the interface, and a core that
    # could open a window is a core that could ask for something outside the
    # Guard.
    excludes=["tkinter", "matplotlib", "PyQt5", "PySide6", "IPython"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="scout-core",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # A console application with no console: the core speaks over a socket and
    # writes JSON lines to its log, and a window flashing up behind the shell on
    # every start is not something to ship.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    # Never elevated, in the manifest as well as in the code
    # (`04-security-privacy.md` section 2).
    uac_admin=False,
    uac_uiaccess=False,
)

collected = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="scout-core",
)
