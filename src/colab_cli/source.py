"""Local text files produced by Windows editors and PowerShell."""

import codecs
import io
from pathlib import Path

import typer
from colab_cli.i18n import echo


def read_source(path: str) -> str:
    try:
        with Path(path).open("rb") as stream:
            # Windows PowerShell 5.1 may write UTF-16 LE with a BOM.
            bom = stream.read(2)
            encoding = (
                "utf-16"
                if bom in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
                else "utf-8-sig"
            )
            stream.seek(0)
            with io.TextIOWrapper(stream, encoding=encoding) as reader:
                return reader.read()
    except UnicodeError:
        echo(f"[colab] Save '{path}' as UTF-8 or UTF-16 with a BOM.", err=True)
    except OSError as error:
        echo(f"[colab] Cannot read '{path}': {error}", err=True)
    raise typer.Exit(2)
