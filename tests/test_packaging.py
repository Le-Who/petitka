"""Сборка для Windows: запуск из любой папки, данные игрока, сообщение об ошибке, состав архива."""

from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "src" / "petitka" / "web" / "img"
sys.path.insert(0, str(ROOT / "packaging"))

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="сборка только для Windows")

# Вместо Python: записывает, с чем её запустили, и по просьбе падает.
STAND_IN = r"""
using System; using System.IO; using System.Text;
static class StandIn {
    static int Main(string[] args) {
        string home = AppDomain.CurrentDomain.BaseDirectory;
        string text = Environment.GetEnvironmentVariable("PETITKA_LAUNCHER") + "\n" + string.Join("\n", args);
        File.WriteAllText(Path.Combine(home, "seen.txt"), text, new UTF8Encoding(false));
        if (Array.IndexOf(args, "--fail") < 0) return 0;
        byte[] reason = Encoding.UTF8.GetBytes("Traceback\nПорт занят другой программой\n");
        Console.OpenStandardError().Write(reason, 0, reason.Length);
        return 3;
    }
}
"""


@pytest.fixture(scope="module")
def compiled(tmp_path_factory: pytest.TempPathFactory) -> tuple[bytes, bytes]:
    import build

    stage = tmp_path_factory.mktemp("compiled")
    build.add_launcher(stage / "launcher.exe", "1.2.3", stage)
    source = stage / "StandIn.cs"
    source.write_text(STAND_IN, encoding="utf-8")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    target = stage / "pythonw.exe"
    subprocess.run([compiler, "/nologo", "/codepage:65001", "/target:winexe", f"/out:{target}", source], check=True)
    return (stage / "launcher.exe").read_bytes(), target.read_bytes()


@pytest.fixture
def package(compiled: tuple[bytes, bytes], tmp_path: Path) -> Path:
    folder = tmp_path / "Моя папка" / "Петитка"
    (folder / "app").mkdir(parents=True)
    (folder / "Петитка.exe").write_bytes(compiled[0])
    (folder / "app" / "pythonw.exe").write_bytes(compiled[1])
    return folder


def launch(package: Path, *arguments: str) -> subprocess.Popen:
    env = {**os.environ, "LOCALAPPDATA": str(package.parent / "Local")}
    return subprocess.Popen([str(package / "Петитка.exe"), *arguments], env=env)


def seen(package: Path) -> tuple[str, list[str]]:
    launcher, *arguments = (package / "app" / "seen.txt").read_text("utf-8").split("\n")
    return launcher, arguments


def read_message(process: subprocess.Popen) -> str:
    """Текст окна с ошибкой. Окно закрывается, как после нажатия «ОК»."""
    import smoke

    try:
        window = smoke.wait_for(lambda: smoke.windows({process.pid}), "окно с ошибкой", 15)[0]
        text = smoke.dialog_text(window)
        smoke.user32.PostMessageW(window, smoke.WM_CLOSE, 0, 0)
        process.wait(10)
        return text
    finally:
        process.kill()


def test_launcher_passes_arguments_unchanged(package: Path):
    tricky = ["--port", "8123", "с пробелом", 'кавычка " внутри', "D:\\папка с пробелом\\", ""]
    assert launch(package, *tricky).wait(20) == 0
    launcher, arguments = seen(package)
    assert Path(launcher) == package / "Петитка.exe"
    assert arguments == ["-X", "utf8", "-m", "petitka", *tricky]


def test_portable_folder_next_to_program_wins(package: Path):
    (package / "Данные").mkdir()
    assert launch(package).wait(20) == 0
    assert seen(package)[1][4:] == ["--data", str(package / "Данные")]
    assert not (package.parent / "Local").exists()


def test_explicit_data_folder_beats_portable_one(package: Path):
    (package / "Данные").mkdir()
    chosen = package.parent / "Другая"
    assert launch(package, "--data", str(chosen)).wait(20) == 0
    assert seen(package)[1][4:] == ["--data", str(chosen)]


def test_failed_start_shows_reason_and_log(package: Path):
    process = launch(package, "--fail")
    text = read_message(process)
    log = package.parent / "Local" / "Petitka" / "logs" / "start.log"
    assert "Порт занят другой программой" in text
    assert str(log) in text
    assert "Порт занят" in log.read_text("utf-8")
    assert process.returncode == 3


def test_incomplete_unpacking_is_explained(package: Path):
    (package / "app" / "pythonw.exe").unlink()
    assert "Распакуйте архив целиком" in read_message(launch(package))


def test_trim_keeps_licenses_and_working_files(tmp_path: Path):
    import build

    kept = ["lib/core.py", "lib/tests/LICENSE", "lib-1.dist-info/METADATA"]
    removed = ["lib/tests/test_core.py", "lib/core.pyi", "lib/__pycache__/core.pyc", "Scripts/lib.exe"]
    for name in kept + removed:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    build.trim(tmp_path)
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()) == sorted(kept)
    assert not (tmp_path / "Scripts").exists()


def test_missing_visual_cpp_is_noticed(tmp_path: Path):
    import native
    import onnxruntime

    library = Path(onnxruntime.__file__).parent / "capi" / "onnxruntime.dll"
    (tmp_path / library.name).write_bytes(library.read_bytes())
    assert "msvcp140.dll" in native.missing_runtime(tmp_path)


def test_icon_has_every_size():
    with Image.open(IMG / "app.ico") as icon:
        assert {side for side, _ in icon.info["sizes"]} == {16, 24, 32, 48, 64, 128, 256}
    with Image.open(IMG / "app-192.png") as picture:
        assert picture.size == (192, 192)
    assert ET.parse(IMG / "app.svg").getroot().get("viewBox") == "0 0 512 512"
