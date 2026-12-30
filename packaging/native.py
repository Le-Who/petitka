"""Проверяет, что библиотекам в сборке хватает файлов Visual C++: на чистой Windows их нет."""

from __future__ import annotations

import re
import struct
from pathlib import Path

RUNTIME = re.compile(r"(msvcp|vcruntime|concrt|vcomp|mfc|vcamp)\d+.*\.dll")
PE32_PLUS = 0x20B


def imported_libraries(path: Path) -> list[str]:
    """Имена DLL из таблиц импорта 64-битного файла, строчными буквами."""
    data = path.read_bytes()
    header = struct.unpack_from("<I", data, 60)[0]
    sections, optional_size = struct.unpack_from("<H12xH", data, header + 6)
    optional = header + 24
    if struct.unpack_from("<H", data, optional)[0] != PE32_PLUS:
        return []
    table = [struct.unpack_from("<4I", data, optional + optional_size + 40 * i + 8) for i in range(sections)]

    def offset(address: int) -> int:
        return next(
            address - start + raw for size, start, raw_size, raw in table if start <= address < start + max(size, raw_size)
        )

    names = []
    # Обычный импорт и отложенный: номер таблицы, размер записи, место имени в ней.
    for index, step, name_at in ((1, 20, 12), (13, 32, 4)):
        address = struct.unpack_from("<I", data, optional + 112 + 8 * index)[0]
        if not address:
            continue
        entry = offset(address)
        while name := struct.unpack_from("<I", data, entry + name_at)[0]:
            start = offset(name)
            names.append(data[start : data.index(b"\0", start)].decode("ascii").lower())
            entry += step
    return names


def missing_runtime(folder: Path) -> dict[str, list[str]]:
    """Каких файлов Visual C++ нет в папке и кому они нужны."""
    files = [p for p in folder.rglob("*") if p.suffix.lower() in {".dll", ".pyd", ".exe"}]
    present = {p.name.lower() for p in files}
    missing: dict[str, list[str]] = {}
    for path in files:
        for name in imported_libraries(path):
            if RUNTIME.fullmatch(name) and name not in present:
                missing.setdefault(name, []).append(path.name)
    return missing
