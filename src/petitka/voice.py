"""Локальное распознавание русской речи через C API Telegram TinyASR."""

from __future__ import annotations

import ctypes
import gzip
import hashlib
import json
import threading
from ctypes import c_char_p, c_float, c_size_t, c_uint32, c_void_p
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from .web import UserError

if TYPE_CHECKING:
    from .catalog import Catalog

DLL = Path(__file__).parent / "data" / "tinyasr.dll"
BUNDLED = DLL.parent / "voice"
REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
SOURCE = f"https://huggingface.co/TelegramMessenger/TinyASR/resolve/{REVISION}/models"


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str

    def cached(self, folder: Path) -> bytes | None:
        path = folder / self.name
        try:
            if path.stat().st_size != self.size:
                return None
            data = path.read_bytes()
        except FileNotFoundError:
            return None
        return data if hashlib.sha256(data).hexdigest() == self.sha256 else None

    def installed(self, folder: Path) -> bytes | None:
        return self.cached(BUNDLED) or self.cached(folder)

    def archive(self, folder: Path, download: bool) -> bytes:
        if data := self.cached(folder):
            return data
        if not download:
            raise UserError("Сначала загрузите модель речи. Нажмите на микрофон ещё раз.")
        raw = bytearray()
        with httpx.stream(
            "GET", f"{SOURCE}/{self.name}", headers={"Accept-Encoding": "identity"}, follow_redirects=True, timeout=30
        ) as response:
            response.raise_for_status()
            for block in response.iter_bytes(128 * 1024):
                raw.extend(block)
                if len(raw) > self.size:
                    break
        if len(raw) != self.size or hashlib.sha256(raw).hexdigest() != self.sha256:
            raise UserError("Скачанный файл TinyASR повреждён. Попробуйте загрузить его ещё раз.")
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / self.name
        draft = target.with_suffix(".tmp")
        try:
            draft.write_bytes(raw)
            draft.replace(target)
        finally:
            draft.unlink(missing_ok=True)
        return bytes(raw)

    def read(self, folder: Path, download: bool) -> bytes:
        return gzip.decompress(self.cached(BUNDLED) or self.archive(folder, download))


SPEECH = ModelFile("en-ru-uk.tzf.gz", 33_400_935, "5215d4e6c90b9c119f1267862d83833ba5b6ea9c28c5df4ebefe4265e26f2f53")
VAD = ModelFile("silero_vad.onnx.gz", 1_936_861, "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13")


def _library() -> ctypes.CDLL:
    try:
        lib = ctypes.CDLL(str(DLL))
        lib.tinyasr_version.argtypes = ()
        lib.tinyasr_version.restype = c_uint32
        if lib.tinyasr_version() != 10:
            raise UserError("Версия TinyASR не подходит. Переустановите приложение.")

        def bind(name, result, *args):
            fn = getattr(lib, "tinyasr_" + name)
            fn.argtypes = args
            fn.restype = result

        bind("load", c_void_p, c_char_p, c_size_t, c_char_p, c_size_t, c_char_p, c_size_t)
        bind("free", None, c_void_p)
        bind("file_new", c_void_p, c_void_p, c_char_p, c_uint32, c_char_p, c_size_t)
        bind("file_set_context", None, c_void_p, c_char_p, c_char_p, c_char_p, c_float)
        bind("file_push", None, c_void_p, c_void_p, c_size_t)
        bind("file_finish", None, c_void_p)
        bind("file_next", c_char_p, c_void_p)
        bind("file_free", None, c_void_p)
    except (OSError, AttributeError) as error:
        raise UserError("Не удалось открыть TinyASR. Нужна полная сборка для Windows x64.") from error
    return lib


class _Recognizer:
    """Модели общие, каждая запись получает свой контекст и отдельный декодер."""

    def __init__(self, folder: Path, download: bool):
        self.lib = _library()
        try:
            speech, vad = SPEECH.read(folder, download), VAD.read(folder, download)
        except httpx.HTTPError as error:
            raise UserError("Не удалось скачать TinyASR с Hugging Face. Проверьте интернет и попробуйте ещё раз.") from error
        except OSError as error:
            raise UserError("Не удалось прочитать или сохранить модель речи. Проверьте место на диске.") from error
        self.model = self.lib.tinyasr_load(speech, len(speech), vad, len(vad), None, 0)
        if not self.model:
            raise UserError("TinyASR не смог открыть модель речи. Переустановите приложение.")

    def close(self) -> None:
        self.lib.tinyasr_free(self.model)

    def decode(self, pcm: bytes, context: str = "") -> str:
        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        record = self.lib.tinyasr_file_new(self.model, b"ru", 0, None, 0)
        if not record:
            raise UserError("Не удалось запустить распознавание речи.")
        try:
            if context:
                self.lib.tinyasr_file_set_context(record, None, context.encode(), None, 0)
            self.lib.tinyasr_file_push(record, samples.ctypes.data, len(samples))
            self.lib.tinyasr_file_finish(record)
            words = []
            while piece := self.lib.tinyasr_file_next(record):
                for word in json.loads(piece):
                    if words and not word.get("join"):
                        words.append(" ")
                    words.append(word["text"])
            return "".join(words).strip()
        finally:
            self.lib.tinyasr_file_free(record)


class Voice:
    """Один экземпляр на оба окна. До первого нажатия микрофона не загружаем библиотеку и не обращаемся к сети."""

    def __init__(self, folder: Path):
        self.folder = folder
        self._lock = threading.Lock()
        self._recognizer: _Recognizer | None = None
        self._closed = False

    def ready(self) -> bool:
        if self._closed:
            return False
        if self._recognizer:
            return True
        try:
            return DLL.is_file() and all(model.installed(self.folder) is not None for model in (SPEECH, VAD))
        except OSError:
            return False

    def _open(self, download: bool) -> _Recognizer:
        if self._recognizer is None and not self._closed:
            self._recognizer = _Recognizer(self.folder, download)
        if self._closed:
            self._release()
            raise UserError("Диктовка остановлена.")
        return self._recognizer

    def prepare(self) -> None:
        with self._lock:
            self._open(download=True)

    def transcribe(self, pcm: bytes, catalog: Catalog | None = None) -> str:
        with self._lock:
            recognizer = self._open(download=False)
            text = recognizer.decode(pcm)
            if not text:
                raise UserError("Не расслышала речь. Поднесите микрофон поближе и попробуйте ещё раз.")
            if catalog and not catalog.by_name(text):
                # Для поиска перепроверяем созвучные названия по самой записи.
                names = [row["ru"] for row in catalog.search(text, limit=8)]
                if names:
                    revised = recognizer.decode(pcm, " ".join(names))
                    if catalog.by_name(revised):
                        return revised
            return text

    def _release(self) -> None:
        if self._recognizer:
            self._recognizer.close()
            self._recognizer = None

    def close(self) -> None:
        self._closed = True
        # Не задерживаем выход из приложения из-за скачивания. В этом случае модель освободит _open.
        if self._recognizer is not None:
            with self._lock:
                self._release()
