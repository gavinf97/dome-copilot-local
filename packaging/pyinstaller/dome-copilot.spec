# PyInstaller build of the `dome-copilot` command for Windows, Linux and macOS.
#
# Run from the repository root, in an environment where the wheel is installed with its mcp and
# keyring extras, so that `dome-copilot mcp` and the keyring work in every build:
#   pip install "$(echo dist/dome_copilot_local-*.whl)[mcp,keyring]" pyinstaller
#   pyinstaller packaging/pyinstaller/dome-copilot.spec --noconfirm --clean
#
# One folder: dist/dome-copilot/ with the program and an _internal folder. The .deb and the
# Windows .zip are made from that folder. A single file would unpack itself on every start, and
# the PDF reader starts the program again for each PDF. The data is read from the installed
# package, so the build uses the same files as the wheel.

from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 - set by PyInstaller
ENTRY = ROOT / "src" / "dome_copilot" / "__main__.py"
NAME = "dome-copilot"

# The files the app reads at run time. The build stops when one is missing, so a release never
# ships without its prompts, schema, page or the font of the PDF report.
REQUIRED = [
    "dome_copilot/vendor",
    "dome_copilot/core/prompts",
    "dome_copilot/core/models.json",
    "dome_copilot/schema",
    "dome_copilot/server/static",
    "dome_copilot/server/pages",
    "dome_copilot/fonts/DejaVuSans.ttf",
    "dome_copilot/fonts/DejaVuSans-Bold.ttf",
    "dome_copilot/providers/providers.yml",
]

datas = collect_data_files("dome_copilot", excludes=["**/__pycache__/**", "**/*.pyc"])
found = {Path(dest).as_posix() for _, dest in datas} | {
    (Path(dest) / Path(src).name).as_posix() for src, dest in datas
}
missing = [p for p in REQUIRED if not any(f == p or f.startswith(p + "/") for f in found)]
if missing:
    raise SystemExit(f"The package data is missing: {', '.join(missing)}")

# pypdfium2 reads PDFs with the PDFium library, which lives in pypdfium2_raw. The hooks of
# pyinstaller-hooks-contrib collect it too, and it is listed here so a change there cannot drop it.
binaries = collect_dynamic_libs("pypdfium2_raw") + collect_dynamic_libs("pypdfium2")
if not binaries:
    raise SystemExit("The PDFium library of pypdfium2 was not found.")
datas += collect_data_files("pypdfium2_raw") + collect_data_files("pypdfium2")
datas += copy_metadata("dome-copilot-local")
# fpdf2 writes the PDF report and keeps a colour profile in its package.
datas += collect_data_files("fpdf")
# The MCP SDK for `dome-copilot mcp`, and the keyring with the back ends it finds through its
# package metadata. The build stops when either is not installed.
datas += collect_data_files("mcp") + copy_metadata("mcp")
datas += copy_metadata("keyring")

# Modules that are imported by name at run time: the PDF worker, which the frozen program runs as
# `dome-copilot --pdf-worker`, the server, and the loops and protocols uvicorn picks when it starts.
hiddenimports = sorted(
    set(collect_submodules("dome_copilot"))
    | set(collect_submodules("uvicorn"))
    # mcp.cli is the SDK's own command line, which needs typer, and Copilot does not use it.
    | set(collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli")))
    | set(collect_submodules("keyring"))
    # fontTools imports the module of each font table by name when fpdf2 reads the font.
    | set(collect_submodules("fontTools.ttLib.tables"))
    | {"dome_copilot.core.pdfworker"}
)

a = Analysis(  # noqa: F821
    [str(ENTRY)],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # unittest stays: the PDF report library imports it.
    excludes=["tkinter", "test", "pydoc_data"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=True,
    upx=False,
    strip=False,
    debug=False,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    name=NAME,
    upx=False,
    strip=False,
)
