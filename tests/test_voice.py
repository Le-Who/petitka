"""Подготовка TinyASR и передача диктовки. Обычные тесты не обращаются к сети и микрофону."""

from __future__ import annotations

import base64
import gzip
import hashlib
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import httpx
import pytest

from petitka import voice
from petitka.catalog import Catalog, fold
from petitka.modules import voice as api
from petitka.web import UserError


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"pcm": None},
        {"pcm": []},
        {"pcm": ""},
        {"pcm": "шум"},
        {"pcm": "AA=\nA"},
        {"pcm": "AA=="},  # неполный отсчёт
        {"pcm": "AAA=", "search": "false"},
        {"pcm": "AAA=", "url": "https://example.test/"},
        {"pcm": "A" * 1_280_004},
    ],
)
def test_invalid_recording_is_rejected_before_starting_the_engine(body):
    with pytest.raises(UserError):
        api.transcribe(SimpleNamespace(), body)


def test_full_30_seconds_and_catalog_hint():
    pcm = b"\x00\x80\xff\x7f" * 240_000

    def decode(raw, names):
        assert raw == pcm
        return "Амур" if names is app.catalog else "Амор"

    app = SimpleNamespace(voice=SimpleNamespace(transcribe=decode), catalog=object())
    recording = {"pcm": base64.b64encode(pcm).decode()}
    assert api.transcribe(app, recording) == {"text": "Амор"}
    assert api.transcribe(app, recording | {"search": True}) == {"text": "Амур"}


def test_packaged_models_are_ready_offline_without_writing_to_profile(models, tmp_path, monkeypatch):
    app, archives, calls = models
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    monkeypatch.setattr(voice, "BUNDLED", bundle)
    for name, archive in archives.items():
        (bundle / name).write_bytes(archive)
    assert app.voice.ready()
    app.voice.prepare()
    assert not calls
    assert not list(app.voice.folder.glob("*.gz"))


@pytest.fixture
def models(tmp_path, monkeypatch):
    # Крошечные архивы вместо весов. Проверяем запросы, кэш и распаковку до передачи в библиотеку.
    archives = {}
    for key in ("SPEECH", "VAD"):
        name = getattr(voice, key).name
        data = archives[name] = gzip.compress(key.encode())
        monkeypatch.setattr(voice, key, voice.ModelFile(name, len(data), hashlib.sha256(data).hexdigest()))

    def load(speech, size, vad, vad_size, *_):
        assert (speech, size, vad, vad_size) == (b"SPEECH", 6, b"VAD", 3)
        return 1

    lib = SimpleNamespace(tinyasr_load=load, tinyasr_free=lambda _: None)
    monkeypatch.setattr(voice, "_library", lambda: lib)
    calls = []

    def answer(request):
        assert request.method == "GET" and not request.content
        assert str(request.url).startswith("https://huggingface.co/TelegramMessenger/TinyASR/resolve/")
        name = request.url.path.split("/")[-1]
        calls.append(name)
        return httpx.Response(200, content=archives[name])

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        monkeypatch.setattr(httpx, "stream", client.stream)
        app = SimpleNamespace(voice=voice.Voice(tmp_path))
        yield app, archives, calls
        app.voice.close()


def test_only_prepare_can_download_models_and_two_windows_share_the_download(models, tmp_path):
    app, archives, calls = models
    assert api.status(app, {}) == {"ready": False}
    with pytest.raises(UserError):
        api.transcribe(app, {"pcm": "AAA="})
    assert not calls
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(lambda _: api.prepare(app, {}), range(2))) == [{"ready": True}] * 2
    app.voice.close()
    app.voice = voice.Voice(tmp_path)
    assert api.status(app, {}) == {"ready": True}
    assert api.prepare(app, {}) == {"ready": True}
    assert calls == list(archives)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == archives


def test_retry_downloads_only_the_corrupt_model(models, tmp_path):
    app, archives, calls = models
    name = voice.VAD.name
    valid = archives[name]
    archives[name] = b"x" * len(valid)
    with pytest.raises(UserError, match="повреждён"):
        api.prepare(app, {})
    assert not (tmp_path / name).exists()
    assert api.status(app, {}) == {"ready": False}
    archives[name] = valid
    (tmp_path / name).write_bytes(b"y" * len(valid))
    assert api.status(app, {}) == {"ready": False}
    api.prepare(app, {})
    assert (tmp_path / name).read_bytes() == valid
    assert calls == [voice.SPEECH.name, name, name]


def test_no_network_is_a_recoverable_error(models, monkeypatch):
    app, _, _ = models

    def offline(*args, **kwargs):
        raise httpx.ReadTimeout("offline")

    with monkeypatch.context() as patch:
        patch.setattr(httpx, "stream", offline)
        with pytest.raises(UserError, match="интернет"):
            api.prepare(app, {})
    assert api.prepare(app, {}) == {"ready": True}


def test_exit_does_not_wait_for_a_download(models, monkeypatch):
    app, _, _ = models
    started, resume = Event(), Event()
    stream = httpx.stream

    def slow(*args, **kwargs):
        started.set()
        assert resume.wait(5)
        return stream(*args, **kwargs)

    monkeypatch.setattr(httpx, "stream", slow)
    with ThreadPoolExecutor(2) as pool:
        download = pool.submit(app.voice.prepare)
        assert started.wait(5)
        try:
            pool.submit(app.voice.close).result(timeout=2)
        finally:
            resume.set()
        with pytest.raises(UserError, match="остановлена"):
            download.result()
    assert not app.voice.ready()


@pytest.mark.skipif(sys.platform != "win32", reason="библиотека только для Windows")
def test_bundled_windows_runtime_accepts_the_model_api(tmp_path):
    app = SimpleNamespace(voice=voice.Voice(tmp_path))
    with pytest.raises(UserError, match="загрузите модель"):
        api.transcribe(app, {"pcm": "AAA="})
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(not os.environ.get("PETITKA_VOICE_MODELS"), reason="нужны модели TinyASR и русский голос Windows")
def test_russian_speech_offline(monkeypatch):
    """PETITKA_VOICE_MODELS указывает на папку с обоими архивами. Звук целиком в памяти."""
    from win32com.client import Dispatch

    monkeypatch.setattr(httpx, "stream", lambda *a, **k: pytest.fail("Запрос в сеть при распознавании"))
    speaker, output, fmt = (Dispatch(f"SAPI.{name}") for name in ("SpVoice", "SpMemoryStream", "SpAudioFormat"))
    speaker.Voice = speaker.GetVoices("Language=419").Item(0)
    fmt.Type = 18  # SAFT16kHz16BitMono
    output.Format = fmt
    speaker.AudioOutputStream = output
    speaker.Speak("Морской ёж")
    data = base64.b64encode(bytes(output.GetData())).decode()
    app = SimpleNamespace(voice=voice.Voice(Path(os.environ["PETITKA_VOICE_MODELS"])), catalog=Catalog.load())
    try:
        assert api.status(app, {})["ready"]
        assert fold(api.transcribe(app, {"pcm": data, "search": True})["text"]) == "морской еж"
        with pytest.raises(UserError, match="речь"):
            api.transcribe(app, {"pcm": base64.b64encode(bytes(32_000)).decode()})
    finally:
        app.voice.close()
