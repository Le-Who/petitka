"""Пересобрать tinyasr.dll из исходников. Нужны Git и Rust для Windows x64 MSVC.

    uv run python tools/prepare_voice.py --check

Библиотека в репозитории собрана с Rust 1.98.0, MSVC 14.50.35717 и Windows SDK 10.0.26100.0.
С другим набором инструментов контрольная сумма может отличаться.
"""

import argparse
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/dkaraush/tinyasr.git"
COMMIT = "c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
TARGET = "x86_64-pc-windows-msvc"
DLL = ROOT / "src/petitka/data/tinyasr.dll"


def build(folder: Path) -> bytes:
    def run(*args: str) -> None:
        subprocess.run(args, cwd=folder, env={**os.environ, "CARGO_TARGET_DIR": str(folder / "target")}, check=True)

    # В репозитории лежат языковые модели. Для сборки нужны только исходники.
    run("git", "init", "--quiet")
    run("git", "fetch", "--quiet", "--depth=1", "--filter=blob:limit=1m", SOURCE, COMMIT)
    run("git", "-c", "core.autocrlf=false", "checkout", COMMIT, "--", "Cargo.toml", "src")
    run(
        "cargo",
        "rustc",
        "--release",
        "--offline",
        "--features",
        "c-api",
        "--crate-type",
        "cdylib",
        "--lib",
        "--target",
        TARGET,
        "--",
        "-Cstrip=symbols",
        "-Clink-arg=/Brepro",
    )
    return (folder / "target" / TARGET / "release" / DLL.name).read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать TinyASR из исходников.")
    parser.add_argument("--check", action="store_true", help="сравнить сборку с DLL в проекте, не заменяя её")
    options = parser.parse_args()
    stage = ROOT / "build"
    stage.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=stage) as folder:
        data = build(Path(folder))
    print(f"{DLL.name}  SHA-256 {hashlib.sha256(data).hexdigest()}")
    if options.check:
        if not DLL.exists() or data != DLL.read_bytes():
            raise SystemExit("Сборка отличается от tinyasr.dll в проекте.")
    else:
        DLL.write_bytes(data)


if __name__ == "__main__":
    main()
