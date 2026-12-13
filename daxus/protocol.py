"""
Pure decoders for DXS-100 response packets.

Everything here works on ``bytes`` only, with no socket access, so it can be
unit tested and fuzzed directly. Every decoder either returns a value or raises
:class:`ProtocolError` (a ``ValueError``); malformed or truncated device data
never escapes as ``struct.error`` or ``IndexError``.

All multi-byte fields are network byte order (big-endian).
"""
import struct
from typing import List, Tuple

#: Response sizes, in bytes, of the fixed-size packets.
CONFIG_SIZE = 448
CHANNEL_INFO_SIZE = 32
CHANNEL_SPAN_SIZE = 28
CHANNEL_TEXT_SIZE = 284
MEASUREMENT_HEADER_SIZE = 10
HEARTBEAT_SIZE = 12

#: The measurement header counts channels in a u16 and each sample is an i16,
#: so no well-formed payload is larger than this, and no device enumerates
#: more channels than the header can count.
MAX_CHANNELS = 0xFFFF
MAX_MEASUREMENT_PAYLOAD = 2 * MAX_CHANNELS

_I16 = struct.Struct('!h')
_U16 = struct.Struct('!H')
_U32 = struct.Struct('!L')
_F64 = struct.Struct('!d')


class ProtocolError(ValueError):
    """A response packet was truncated or carried impossible values."""


def _unpack(fmt: struct.Struct, data: bytes, pos: int, what: str):
    if pos < 0 or len(data) < pos + fmt.size:
        raise ProtocolError(
            f'{what} at offset {pos} needs {fmt.size} bytes, '
            f'packet has {len(data)}')
    return fmt.unpack_from(data, pos)[0]


def i16(data: bytes, pos: int = 0) -> int:
    """Signed 16-bit integer at ``pos``."""
    return _unpack(_I16, data, pos, 'i16')


def u16(data: bytes, pos: int = 0) -> int:
    """Unsigned 16-bit integer at ``pos``."""
    return _unpack(_U16, data, pos, 'u16')


def u32(data: bytes, pos: int = 0) -> int:
    """Unsigned 32-bit integer at ``pos``."""
    return _unpack(_U32, data, pos, 'u32')


def f64(data: bytes, pos: int = 0) -> float:
    """IEEE-754 double at ``pos``."""
    return _unpack(_F64, data, pos, 'f64')


def chars(data: bytes, pos: int, length: int) -> str:
    """Null-padded UTF-8 string field; undecodable bytes become U+FFFD."""
    if pos < 0 or length < 0 or len(data) < pos + length:
        raise ProtocolError(
            f'{length}-byte string at offset {pos} does not fit in a '
            f'{len(data)}-byte packet')
    return data[pos:pos + length].strip(b'\0').decode('utf-8', 'replace')


def _require_size(data: bytes, size: int, what: str) -> None:
    if len(data) < size:
        raise ProtocolError(
            f'{what} response is {len(data)} bytes, expected {size}')


def decode_config(data: bytes) -> Tuple[str, int, int]:
    """System status response -> (name, waveform field, channel count)."""
    _require_size(data, CONFIG_SIZE, 'config')
    return chars(data, 24, 32), u32(data, 12), u32(data, 16)


def decode_channel_info(data: bytes) -> Tuple[int, int]:
    """Channel query response -> (channel id, slot number)."""
    _require_size(data, CHANNEL_INFO_SIZE, 'channel info')
    return u32(data, 8), u32(data, 16)


def decode_channel_span(data: bytes) -> Tuple[float, float, int]:
    """Channel span response -> (span top, span bottom, attenuation code)."""
    _require_size(data, CHANNEL_SPAN_SIZE, 'channel span')
    return f64(data, 8), f64(data, 16), u32(data, 24)


def decode_channel_text(data: bytes) -> Tuple[str, str]:
    """Channel text response -> (units, label)."""
    _require_size(data, CHANNEL_TEXT_SIZE, 'channel text')
    return chars(data, 28, 20), chars(data, 156, 40)


def decode_measurement_header(data: bytes) -> Tuple[int, int]:
    """Acquisition header -> (channel count, payload length in bytes).

    The length field counts two header bytes that are not part of the
    payload; a value below 2 or a payload larger than any channel count
    could produce is rejected before anything is read from the socket.
    """
    _require_size(data, MEASUREMENT_HEADER_SIZE, 'measurement header')
    num_chan = u16(data, 2)
    length = u32(data, 4)
    if length < 2:
        raise ProtocolError(f'measurement length field {length} is below 2')
    payload_len = length - 2
    if payload_len > MAX_MEASUREMENT_PAYLOAD:
        raise ProtocolError(f'measurement payload of {payload_len} bytes')
    return num_chan, payload_len


def decode_measurements(payload: bytes, num_chan: int) -> List[int]:
    """Raw signed samples for the first ``num_chan`` channels."""
    if num_chan < 0:
        raise ProtocolError(f'negative channel count {num_chan}')
    _require_size(payload, 2 * num_chan, 'measurement payload')
    return [i16(payload, 2 * chan) for chan in range(num_chan)]
