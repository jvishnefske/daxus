"""Fuzz the pure DXS-100 packet decoders in daxus.protocol.

Byte 0 selects a decoder, the rest is the packet. Oracles: only ProtocolError
may escape; decoded values are in range; samples round-trip through
decode_measurements; header lengths stay within the protocol bound.
"""
import struct
import sys

import atheris

with atheris.instrument_imports(include=["daxus"]):
    from daxus import protocol
    from daxus.protocol import ProtocolError


def _fields(data: bytes) -> None:
    pos = data[0] if data else 0
    value = protocol.u16(data, pos)
    if not 0 <= value <= 0xFFFF:
        raise AssertionError(f"u16 out of range: {value}")
    if not -0x8000 <= protocol.i16(data, pos) <= 0x7FFF:
        raise AssertionError("i16 out of range")
    if not 0 <= protocol.u32(data, pos) <= 0xFFFFFFFF:
        raise AssertionError("u32 out of range")
    protocol.f64(data, pos)
    protocol.chars(data, pos, len(data) // 2)


def _header(data: bytes) -> None:
    num_chan, payload_len = protocol.decode_measurement_header(data)
    if not 0 <= payload_len <= protocol.MAX_MEASUREMENT_PAYLOAD:
        raise AssertionError(f"payload length {payload_len} escaped the bound")
    if not 0 <= num_chan <= protocol.MAX_CHANNELS:
        raise AssertionError(f"channel count {num_chan}")


def _measurements(data: bytes) -> None:
    num_chan = data[0] if data else 0
    payload = data[1:]
    values = protocol.decode_measurements(payload, num_chan)
    if len(values) != num_chan:
        raise AssertionError("wrong sample count")
    packed = b"".join(struct.pack("!h", v) for v in values)
    if packed != payload[:2 * num_chan]:
        raise AssertionError("samples do not round-trip")


_TARGETS = (
    _fields,
    _header,
    _measurements,
    protocol.decode_config,
    protocol.decode_channel_info,
    protocol.decode_channel_span,
    protocol.decode_channel_text,
)


def TestOneInput(data: bytes) -> None:
    if not data:
        return
    target = _TARGETS[data[0] % len(_TARGETS)]
    try:
        target(data[1:])
    except ProtocolError:
        pass


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
