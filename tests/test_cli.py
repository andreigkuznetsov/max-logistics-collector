"""Проверки реального запуска установленного пакета вне репозитория."""

from importlib.metadata import metadata, version
import os
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest


def run_cli(tmp_path, *args):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    # Ловим зависимость от системной кодировки и локальных настроек.
    env["PYTHONIOENCODING"] = "ascii"
    env["PYTHONUTF8"] = "0"
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        env[name] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, "-m", "max_logistics_collector", *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        timeout=10,
    )
    # Строгое декодирование: неверная кодировка должна провалить тест.
    return (
        result.returncode,
        result.stdout.decode("utf-8").replace("\r\n", "\n"),
        result.stderr.decode("utf-8").replace("\r\n", "\n"),
    )


@pytest.mark.parametrize("args", [(), ("--help",), ("-h",)])
def test_russian_help(tmp_path, args):
    code, out, err = run_cli(tmp_path, *args)
    assert code == 0
    assert err == ""
    assert "Использование:" in out
    assert "Параметры:" in out
    assert "сборщик ещё не реализован" in out
    assert "--help" in out and "--version" in out
    assert "показать справку" in out
    assert "\x1b" not in out


def test_version_matches_installed_and_source_metadata(tmp_path):
    source = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with source.open("rb") as stream:
        project = tomllib.load(stream)["project"]
    installed = version("max-logistics-collector")
    assert installed == project["version"]
    assert run_cli(tmp_path, "--version") == (
        0, f"max-logistics-collector {installed}\n", ""
    )
    # Порядок ограничений при сборке может нормализоваться setuptools.
    assert set(metadata("max-logistics-collector")["Requires-Python"].split(",")) == {
        ">=3.14", "<3.15"
    }


@pytest.mark.parametrize("argument", ["--unknown", "--ver", "рейс", "--version=1"])
def test_invalid_arguments(tmp_path, argument):
    code, out, err = run_cli(tmp_path, argument)
    assert code == 2
    assert out == ""
    assert "Использование:" in err
    assert "Ошибка: неизвестные аргументы:" in err
    assert argument in err


@pytest.mark.parametrize("args", [(), ("--help",), ("-h",), ("--version",), ("--unknown",)])
def test_no_working_files(tmp_path, args):
    before = set(tmp_path.rglob("*"))
    code, _, _ = run_cli(tmp_path, *args)
    assert code == (2 if args == ("--unknown",) else 0)
    created = set(tmp_path.rglob("*")) - before
    assert not [p for p in created if "__pycache__" not in p.parts]


def test_no_network_or_browser_calls(tmp_path):
    # sitecustomize блокирует обращения в дочернем Python до импорта CLI.
    guard = tmp_path / "sitecustomize.py"
    guard.write_text(
        "import sys\n"
        "def guard(event, args):\n"
        "    if event.startswith(('socket.', 'subprocess.', 'os.system', 'os.startfile')):\n"
        "        raise RuntimeError('External operation forbidden: ' + event)\n"
        "sys.addaudithook(guard)\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(tmp_path)
    probe = subprocess.run(
        [sys.executable, "-c", "import socket; socket.socket()"],
        cwd=tmp_path, env=env, capture_output=True, timeout=10,
    )
    assert probe.returncode != 0
    assert b"External operation forbidden: socket.__new__" in probe.stderr
    for args in ([], ["--help"], ["-h"], ["--version"], ["--unknown"]):
        result = subprocess.run(
            [sys.executable, "-m", "max_logistics_collector", *args],
            cwd=tmp_path, env=env, capture_output=True, timeout=10,
        )
        expected = 2 if args == ["--unknown"] else 0
        assert result.returncode == expected, result.stderr
