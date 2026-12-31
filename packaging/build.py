"""Собирает переносную версию для Windows: `.venv/Scripts/python.exe packaging/build.py`.

Результат: dist/Petitka-<версия>-windows-x64.zip и файл с его SHA-256.
"""

from __future__ import annotations

import compileall
import fnmatch
import os
import platform
import py_compile
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from native import missing_runtime
from notices import build_notices, is_license

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = Path(__file__).resolve().parent / "windows"
DIST = ROOT / "dist"
FOLDER = "Петитка"
REPOSITORY = "https://github.com/pupa-jupa/dunitka"
AGENT = "game-companion/1.0"
# Проводник не распаковывает файлы с полным путём длиннее 260 знаков, поэтому внутри архива нужен запас.
LONGEST_PATH = 140


@dataclass(frozen=True)
class Download:
    url: str
    sha256: str

    def fetch(self) -> Path:
        """Скачивает файл в кеш вне репозитория и каждый раз сверяет контрольную сумму."""
        cache = Path(os.environ["LOCALAPPDATA"]) / "petitka-build"
        path = cache / f"{self.sha256[:12]}-{self.url.rsplit('/', 1)[-1]}"
        if not path.exists():
            cache.mkdir(parents=True, exist_ok=True)
            request = urllib.request.Request(self.url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                path.write_bytes(response.read())
        if sha256(path.read_bytes()).hexdigest() != self.sha256:
            path.unlink()
            raise SystemExit(f"Контрольная сумма не совпала: {self.url}")
        return path


PYTHON = Download(
    "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip",
    "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38",
)
# onnxruntime требует msvcp140*.dll, которых нет ни в Python, ни в чистой Windows.
VISUAL_CPP = Download(
    "https://files.pythonhosted.org/packages/c2/6e/7ba5696e9d8c1bcb01352f06e441497c308e84f75aba598400646ab31ca7/"
    "msvc_runtime-14.51.36231-cp313-cp313-win_amd64.whl",
    "f3c3ac4f733a774f6ae209567e533bfde6f72dc1c10977733bfe09ce01e5b624",
)
VISUAL_CPP_FILES = ("msvcp140.dll", "msvcp140_1.dll")

# Нужны только серверу MCP, экспорту моделей и HTTPS в pywebview. Петитка их не вызывает.
UNUSED_PACKAGES = ("mcp", "pywin32", "pyjwt", "cryptography", "flatbuffers", "protobuf")
UNUSED_FILES = (
    "*/tests/*",
    "*/test/*",
    "*/__pycache__/*",
    "*.pyi",
    "*.h",
    "*.lib",
    "*.pdb",
    "*.pxd",
    "*.pyx",
    "bin/*",
    "Scripts/*",
    "PIL/_avif.*.pyd",
    "numpy/f2py/*",
    "onnxruntime/transformers/*",
    "onnxruntime/tools/*",
    "onnxruntime/quantization/*",
    "webview/lib/pywebview-android.jar",
    "clr_loader/ffi/dlls/x86/*",
)


def run(*command: str | Path) -> str:
    """Запускает команду из корня репозитория и возвращает её вывод."""
    result = subprocess.run([str(part) for part in command], cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise SystemExit(f"Не удалось: {command[0]}\n{result.stdout}{result.stderr}")
    return result.stdout


def app_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def add_python(app: Path) -> None:
    with zipfile.ZipFile(PYTHON.fetch()) as archive:
        archive.extractall(app)
    # Файл ._pth отключает переменные окружения и чужие пакеты: работает только то, что лежит в папке.
    (app / "python313._pth").write_text("python313.zip\n.\nLib\\site-packages\n", encoding="utf-8")
    with zipfile.ZipFile(VISUAL_CPP.fetch()) as archive:
        for name in archive.namelist():
            if name.rsplit("/", 1)[-1] in VISUAL_CPP_FILES and "/Scripts/" not in name:
                (app / name.rsplit("/", 1)[-1]).write_bytes(archive.read(name))


def add_packages(site: Path, requirements: Path) -> None:
    prune = [part for name in UNUSED_PACKAGES for part in ("--prune", name)]
    run("uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-header", *prune, "--output-file", requirements)
    run("uv", "pip", "install", "--python", sys.executable, "--no-deps", "--require-hashes", "--target", site, "-r", requirements)


def add_petitka(site: Path) -> None:
    """Копирует пакет без файлов, которые исключает .gitignore."""
    listed = run("git", "-c", "core.quotepath=off", "ls-files", "--cached", "--others", "--exclude-standard", "src/petitka")
    for name in sorted(set(listed.splitlines())):
        source = ROOT / name
        if source.is_file():
            target = site / Path(name).relative_to("src")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def add_voice(site: Path) -> None:
    """В релиз входят оба проверенных архива TinyASR. Для сборки без сети можно указать папку с ними."""
    from petitka.voice import SPEECH, VAD

    local = os.environ.get("PETITKA_VOICE_MODELS")
    cache = Path(local) if local else DIST / "voice"
    target = site / "petitka" / "data" / "voice"
    target.mkdir(parents=True, exist_ok=True)
    for model in (SPEECH, VAD):
        (target / model.name).write_bytes(model.archive(cache, download=not local))


def is_unused(relative: str) -> bool:
    return any(fnmatch.fnmatchcase(relative, pattern) for pattern in UNUSED_FILES)


def trim(site: Path) -> None:
    for path in sorted(site.rglob("*"), reverse=True):
        if path.is_dir():
            if not any(path.iterdir()):
                path.rmdir()
        elif is_unused(path.relative_to(site).as_posix()) and not is_license(path):
            path.unlink()


def add_launcher(target: Path, version: str, stage: Path) -> None:
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    if not compiler.exists():
        raise SystemExit(f"Нет компилятора C#: {compiler}")
    info = stage / "AssemblyInfo.cs"
    info.write_text(
        "using System.Reflection;\n"
        '[assembly: AssemblyTitle("Петитка")]\n[assembly: AssemblyProduct("Петитка")]\n'
        '[assembly: AssemblyDescription("Личный помощник для Petit Planet")]\n'
        '[assembly: AssemblyCopyright("GNU AGPL 3.0 или новее")]\n'
        f'[assembly: AssemblyVersion("{version}.0")]\n[assembly: AssemblyInformationalVersion("{version}")]\n',
        encoding="utf-8",
    )
    run(
        compiler,
        "/nologo",
        "/utf8output",
        "/codepage:65001",
        "/target:winexe",
        "/platform:x64",
        "/optimize+",
        "/warnaserror+",
        f"/win32icon:{ROOT / 'src/petitka/web/img/app.ico'}",
        f"/win32manifest:{WINDOWS / 'launcher.manifest'}",
        f"/out:{target}",
        WINDOWS / "Launcher.cs",
        info,
    )


def source_note(version: str) -> str:
    commit = run("git", "rev-parse", "HEAD").strip()
    changed = run("git", "status", "--porcelain", "--", "src", "packaging", "pyproject.toml", "uv.lock", "LICENSE").strip()
    note = "\nСборка сделана с изменениями, которых ещё нет в этой версии кода.\n" if changed else ""
    return (
        f"Петитка {version}\nИсходный код: {REPOSITORY}/tree/{commit}\nКоммит: {commit}\n{note}\n"
        f"Python: {PYTHON.url}\nАдреса остальных библиотек: файл «Лицензии библиотек.txt».\n"
    )


def write_zip(bundle: Path, target: Path) -> None:
    moment = datetime.fromtimestamp(int(run("git", "log", "-1", "--format=%ct")), UTC).timetuple()[:6]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(p for p in bundle.rglob("*") if p.is_file()):
            name = f"{FOLDER}/{path.relative_to(bundle).as_posix()}"
            if len(name) > LONGEST_PATH:
                raise SystemExit(f"Слишком длинный путь для распаковки в Проводнике: {name}")
            info = zipfile.ZipInfo(name, moment)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())


def build() -> Path:
    if sys.platform != "win32" or platform.machine().lower() != "amd64" or sys.version_info[:2] != (3, 13):
        raise SystemExit("Сборка идёт только на Windows x64 с Python 3.13.")
    version = app_version()
    DIST.mkdir(exist_ok=True)
    target = DIST / f"Petitka-{version}-windows-x64.zip"
    with tempfile.TemporaryDirectory(prefix="petitka-build-") as temporary:
        stage = Path(temporary).resolve()
        bundle, app = stage / FOLDER, stage / FOLDER / "app"
        site = app / "Lib" / "site-packages"
        site.mkdir(parents=True)
        print("Python и библиотеки...", flush=True)
        add_python(app)
        add_packages(site, stage / "requirements.txt")
        add_petitka(site)
        add_voice(site)
        trim(site)
        if missing := missing_runtime(app):
            raise SystemExit(f"На чистой Windows не хватит библиотек: {missing}")
        print("Запуск, лицензии, байт-код...", flush=True)
        add_launcher(bundle / f"{FOLDER}.exe", version, stage)
        extra = {
            "CPython 3.13": ("Адрес: https://www.python.org", [app / "LICENSE.txt"]),
            "Microsoft Visual C++ Runtime": (
                f"Файлы {', '.join(VISUAL_CPP_FILES)}. Условия распространения: "
                "https://visualstudio.microsoft.com/license-terms/",
                [],
            ),
        }
        (bundle / "Лицензии библиотек.txt").write_text(build_notices(app, site, extra), encoding="utf-8")
        shutil.copyfile(ROOT / "LICENSE", bundle / "LICENSE")
        (bundle / "Исходный код.txt").write_text(source_note(version), encoding="utf-8")
        readme = (WINDOWS / "Прочти меня.txt").read_text(encoding="utf-8").replace("{version}", version)
        (bundle / "Прочти меня.txt").write_text(readme, encoding="utf-8-sig")
        # Дата файла после распаковки меняется, поэтому байт-код не должен с ней сверяться.
        if not compileall.compile_dir(
            site, quiet=1, stripdir=str(app), workers=0, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH
        ):
            raise SystemExit("Не удалось скомпилировать часть модулей.")
        print("Архив...", flush=True)
        size = sum(p.stat().st_size for p in bundle.rglob("*") if p.is_file())
        write_zip(bundle, stage / target.name)
        shutil.move(stage / target.name, target)
    digest = sha256(target.read_bytes()).hexdigest()
    target.with_name(f"{target.name}.sha256").write_text(f"{digest} *{target.name}\n", encoding="ascii", newline="\n")
    print(f"{target}\nархив {target.stat().st_size / 1e6:.0f} МБ, на диске {size / 1e6:.0f} МБ\nSHA-256 {digest}")
    return target


if __name__ == "__main__":
    build()
