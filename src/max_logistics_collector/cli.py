"""Информационный CLI без браузера, сети и рабочих файлов."""

import argparse
from importlib.metadata import version
import sys


class RussianParser(argparse.ArgumentParser):
    """Русская диагностика для CLI без параметров со значениями."""

    def format_usage(self) -> str:
        return super().format_usage().replace("usage: ", "Использование: ", 1)

    def format_help(self) -> str:
        return super().format_help().replace("usage: ", "Использование: ", 1)

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, f"Ошибка: неизвестные аргументы: {message}\n")


def main(argv: list[str] | None = None) -> int:
    """Вывести справку, версию либо диагностику неверного вызова."""
    # UTF-8 также при перенаправлении вывода в Windows PowerShell.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = RussianParser(
        prog="python -m max_logistics_collector",
        description=(
            "Локальный сбор сообщений MAX для учёта логистических нарушений. "
            "Подготовка прототипа: сборщик ещё не реализован."
        ),
        usage="%(prog)s [-h | --help | --version]",
        add_help=False,
        allow_abbrev=False,
        color=False,
    )
    options = parser.add_argument_group("Параметры")
    options.add_argument("-h", "--help", action="store_true", help="показать справку и выйти")
    options.add_argument("--version", action="store_true", help="показать версию и выйти")
    args = sys.argv[1:] if argv is None else argv
    unknown = [arg for arg in args if arg not in {"-h", "--help", "--version"}]
    if unknown:
        parser.error(" ".join(unknown))
    known = parser.parse_args(args)
    if known.version and not known.help:
        print(f"max-logistics-collector {version('max-logistics-collector')}")
    else:
        print(parser.format_help(), end="")
    return 0
