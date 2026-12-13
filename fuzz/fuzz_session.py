"""Fuzz a whole Daxus session over a scripted fake socket.

The fake device answers every recv() from the fuzz input (in chunks whose
size byte 0 picks) and then reports EOF. Daxus connects, enumerates channels
and takes up to three measurements. Oracles: the session always terminates,
and only ProtocolError or ConnectionError may escape.
"""
import contextlib
import io
import sys

import atheris

with atheris.instrument_imports(include=["daxus"]):
    from daxus import Daxus, ProtocolError


class ScriptedSocket:
    """recv() hands out the scripted bytes; b'' once they run out (EOF)."""

    def __init__(self, script: bytes, chunk: int, flush_consumes: bool):
        self.script = script
        self.pos = 0
        self.chunk = chunk
        self.flush_consumes = flush_consumes
        self.timeout = None
        self.sent = 0

    def settimeout(self, timeout) -> None:
        self.timeout = timeout

    def send(self, packet: bytes) -> int:
        self.sent += 1
        return len(packet)

    def recv(self, size: int) -> bytes:
        if size <= 0:
            raise AssertionError(f"recv({size}) requested")
        if self.timeout == 0 and not self.flush_consumes:
            raise BlockingIOError
        out = self.script[self.pos:self.pos + min(size, self.chunk)]
        self.pos += len(out)
        return out

    def close(self) -> None:
        self.script = b""


def TestOneInput(data: bytes) -> None:
    if len(data) < 2:
        return
    sock = ScriptedSocket(
        data[2:], chunk=1 + data[0] % 64, flush_consumes=bool(data[1] & 1))
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            with Daxus(connection=sock) as daxus:
                for _ in range(3):
                    daxus.get_measurements()
        except (ProtocolError, ConnectionError):
            pass


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
