# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, collect_data_files


rembg_datas, rembg_binaries, rembg_hiddenimports = collect_all("rembg")
onnx_datas, onnx_binaries, onnx_hiddenimports = collect_all("onnxruntime")

analysis = Analysis(
    ["src/artwork_restorer/main.py"],
    pathex=["src"],
    binaries=rembg_binaries + onnx_binaries,
    datas=(
        rembg_datas
        + onnx_datas
        + collect_data_files("PySide6", includes=["plugins/platforms/*"])
        + [
            ("src/artwork_restorer/styles.qss", "artwork_restorer"),
            ("config.json", "."),
        ]
    ),
    hiddenimports=rembg_hiddenimports + onnx_hiddenimports,
    excludes=["pytest", "pytest_qt", "tests"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="ArtworkRestorer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
coll = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=True,
    name="ArtworkRestorer",
)
