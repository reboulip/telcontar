"""The reader process: files are parsed beside the daemon, never inside it.

The parsers (``formats.py``) read files that nobody checked, partly with C and C++ code. In a process
of its own, a parser that crashes, hangs or fills the memory takes nothing else with it, and its
memory goes back to the system: a reader with no work for ``IDLE_SECONDS`` is stopped. It runs with
the rights of the user: this is a separation, not a sandbox.

The parent sends one JSON line (``job``, ``suffix``, ``size``, options of the job) and then ``size`` bytes: the file it has
open and has checked, not a path. The reader answers with one JSON line. It says ``ready`` first, so a
reader that cannot start is an error of the installation, and never a corrupt file. Callers on
several threads get a reader each.
"""

from __future__ import annotations

import atexit
import base64
import io
import json
import os
import subprocess
import sys
import threading
from typing import Any, BinaryIO

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction import formats
from telcontar.core.extraction.formats import CORRUPT, ExtractionFailed

TIMEOUT = "timeout"
IDLE_SECONDS = 60.0
START_SECONDS = 30.0
READER_COMMAND = "_read-files"
"""The hidden ``tct`` command that runs ``serve`` (see ``telcontar.cli.main``)."""

_CHUNK = 1024 * 1024
_idle: list[_Reader] = []


def read_text(stream: BinaryIO, suffix: str, timeout: float) -> str:
    """The text of the file in ``stream``. Raise ``ExtractionFailed``."""
    return str(_ask("text", stream, suffix, timeout))


def read_pdf_info(stream: BinaryIO, timeout: float) -> dict[str, str]:
    """The Info dictionary of the PDF in ``stream``. Raise ``ExtractionFailed``."""
    return dict(_ask("pdf_info", stream, ".pdf", timeout))


def read_scan(
    stream: BinaryIO, suffix: str, page: int, model: list[str], timeout: float
) -> tuple[str, int]:
    """The text of one page read as an image, and the number of pages. ``model``: the paths of the
    files of ``page_reader`` (the reader process knows no settings). Raise ``ExtractionFailed``."""
    text, pages = _ask("ocr", stream, suffix, timeout, page=page, model=model)
    return str(text), int(pages)


def read_image(
    stream: BinaryIO, suffix: str, page: int, timeout: float
) -> tuple[str, int, int, int]:
    """One page as a JPEG in base 64, its width, its height, and the number of pages."""
    data, width, height, pages = _ask("image", stream, suffix, timeout, page=page)
    return str(data), int(width), int(height), int(pages)


def _ask(job: str, stream: BinaryIO, suffix: str, timeout: float, **options: Any) -> Any:
    for _ in range(2):  # a reader that somebody else killed must not make a good file corrupt
        try:
            reader = _idle.pop()
        except IndexError:
            reader = _Reader()
        reader.keep()
        try:
            answer = reader.ask({"job": job, "suffix": suffix, **options}, stream, timeout)
        except BaseException:
            reader.stop()
            raise
        if answer is None:
            reader.stop()
            continue
        reader.rest()
        if "failed" in answer:
            raise ExtractionFailed(answer["failed"])
        if "broken" in answer:
            raise _broken(answer["broken"])
        return answer["result"]
    raise ExtractionFailed(CORRUPT)


def _broken(detail: str) -> TctError:
    return TctError(
        ErrorCode.internal,
        f"the file reader cannot run: {detail}",
        "reinstall telcontar (uv tool install --reinstall telcontar)",
    )


def _command() -> list[str]:
    if getattr(sys, "frozen", False):  # a frozen build has no ``-m``: the exe is ``tct`` itself
        return [sys.executable, READER_COMMAND]
    return [sys.executable, "-P", "-m", "telcontar", READER_COMMAND]  # -P: never import from cwd


class _Reader:
    """One reader process and the pipes to it."""

    def __init__(self) -> None:
        self._process = subprocess.Popen(
            _command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._timer: threading.Timer | None = None
        if self._answer(START_SECONDS) != {"ready": True}:
            self.stop()
            raise _broken("it does not start")

    def ask(self, request: dict[str, Any], stream: BinaryIO, timeout: float) -> Any:
        """The answer, or ``None`` when the reader died. Raise ``ExtractionFailed(timeout)``."""
        size = stream.seek(0, io.SEEK_END)
        stream.seek(0)
        return self._answer(timeout, ({**request, "size": size}, stream))

    def _answer(
        self, timeout: float, request: tuple[dict[str, Any], BinaryIO] | None = None
    ) -> Any:
        late = threading.Event()

        def give_up() -> None:
            late.set()
            self._process.kill()  # unblocks the write or the read below

        timer = threading.Timer(timeout, give_up)
        timer.daemon = True
        timer.start()
        try:
            if request is not None:
                self._send(*request)
            assert self._process.stdout is not None
            line = self._process.stdout.readline()
        except BrokenPipeError, ConnectionResetError:
            line = b""
        except OSError as exc:  # Windows says EINVAL for a pipe whose reader is gone
            if self._process.poll() is None and not late.is_set():
                raise exc
            line = b""
        finally:
            timer.cancel()
        if late.is_set():
            raise ExtractionFailed(TIMEOUT)
        return json.loads(line) if line.endswith(b"\n") else None

    def _send(self, request: dict[str, Any], stream: BinaryIO) -> None:
        pipe = self._process.stdin
        assert pipe is not None
        pipe.write(json.dumps(request).encode() + b"\n")
        left = request["size"]
        while left:
            block = stream.read(min(_CHUNK, left))
            if not block:
                raise OSError("the file became shorter while it was read")
            pipe.write(block)
            left -= len(block)
        pipe.flush()

    def rest(self) -> None:
        """Wait for more work, for a while."""
        self._timer = threading.Timer(IDLE_SECONDS, self._retire)
        self._timer.daemon = True
        self._timer.start()
        _idle.append(self)

    def keep(self) -> None:
        if self._timer is not None:
            self._timer.cancel()

    def _retire(self) -> None:
        try:
            _idle.remove(self)  # whoever takes it out of the list owns it
        except ValueError:
            return
        self.stop()

    def stop(self) -> None:
        self._process.kill()
        self._process.wait()
        for pipe in (self._process.stdin, self._process.stdout):
            try:
                if pipe is not None:
                    pipe.close()
            except OSError:  # unsent bytes of a dead reader
                pass


@atexit.register
def _stop_all() -> None:
    while _idle:
        reader = _idle.pop()
        reader.keep()
        reader.stop()


# -- the other side ----------------------------------------------------------------------------------


def serve() -> None:
    """The reader process: answer until the parent closes the pipe or dies."""
    requests = sys.stdin.buffer
    answers = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # a library that prints must not write into the answers

    def answer(**fields: Any) -> None:
        answers.write(json.dumps(fields).encode() + b"\n")
        answers.flush()

    answer(ready=True)
    while line := requests.readline():
        request = json.loads(line)
        stream = io.BytesIO(requests.read(request["size"]))
        try:
            if request["job"] == "pdf_info":
                answer(result=formats.pdf_info(stream))
            elif request["job"] == "image":
                jpeg, *facts = formats.page_jpeg(stream, request["suffix"], request["page"])
                answer(result=[base64.b64encode(jpeg).decode(), *facts])
            elif request["job"] == "ocr":
                from telcontar.core.inference import ocr  # numpy and Pillow: only for a scan

                page = formats.page_image(stream, request["suffix"], request["page"], ocr.PAGE_SIDE)
                answer(result=[ocr.page_reader(*request["model"]).read(page[0]), page[1]])
            else:
                answer(result=formats.read(stream, request["suffix"]))
        except ExtractionFailed as failure:
            answer(failed=failure.reason)
        except ImportError as exc:  # a broken install must not turn every document into "corrupt"
            answer(broken=str(exc))
        except Exception:  # hostile input: whatever a parser raises means that it does not parse
            answer(failed=CORRUPT)
