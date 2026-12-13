"""Decoder and socket-path tests, including regressions found by fuzz/."""
import struct

import pytest

from daxus import Daxus
from daxus import protocol
from daxus.protocol import ProtocolError


def config_packet(name=b'DXS-100', channels=2, wave=7):
    data = bytearray(protocol.CONFIG_SIZE)
    struct.pack_into('!LL', data, 12, wave, channels)
    data[24:24 + len(name)] = name
    return bytes(data)


def channel_packets(num, label):
    info = bytearray(protocol.CHANNEL_INFO_SIZE)
    struct.pack_into('!L', info, 8, 100 + num)
    struct.pack_into('!L', info, 16, num)
    span = bytearray(protocol.CHANNEL_SPAN_SIZE)
    struct.pack_into('!ddL', span, 8, 10.0, -10.0, 3)
    text = bytearray(protocol.CHANNEL_TEXT_SIZE)
    text[28:31] = b'psi'
    text[156:156 + len(label)] = label
    return [bytes(info), bytes(span), bytes(text)]


def measurement_packets(samples, reported=None, length=None):
    payload = b''.join(struct.pack('!h', s) for s in samples)
    header = struct.pack(
        '!HHLH', 0, len(samples) if reported is None else reported,
        len(payload) + 2 if length is None else length, 0)
    return [header, payload]


class FakeDevice:
    """Socket stand-in: each send() of a request queues its response.

    ``chunk`` limits how many bytes one recv() returns, to exercise
    partial reads; ``measurements`` is a list of [header, payload] replies.
    """

    def __init__(self, labels=(b'pressure', b'temp'), measurements=(),
                 chunk=7, config=None):
        self.labels = list(labels)
        self.measurements = list(measurements)
        self.chunk = chunk
        # Daxus enumerates as many channels as the config's offset-12 field.
        self.config = config or config_packet(wave=len(self.labels))
        self.pending = bytearray()
        self.timeout = None
        self.closed = False

    def settimeout(self, timeout):
        self.timeout = timeout

    def send(self, packet):
        type_ = struct.unpack_from('!L', packet)[0]
        if type_ == 0x80000010:
            self.pending += bytes(protocol.HEARTBEAT_SIZE)
        elif type_ == 0x80000001:
            self.pending += self.config
        elif type_ in (0x80000100, 0x80000104, 0x8000010c):
            num = struct.unpack_from('!L', packet, 8)[0]
            index = [0x80000100, 0x80000104, 0x8000010c].index(type_)
            self.pending += channel_packets(num, self.labels[num - 1])[index]
        elif type_ == 0x80000014 and self.measurements:
            self.pending += b''.join(self.measurements.pop(0))
        return len(packet)

    def recv(self, size):
        if self.timeout == 0 and not self.pending:
            raise BlockingIOError
        out = bytes(self.pending[:min(size, self.chunk)])
        del self.pending[:len(out)]
        return out

    def close(self):
        self.closed = True


def test_field_decoders_and_u16_is_unsigned():
    """REGRESSION: u16 used the signed '!h' format (0xFFFF read as -1)."""
    assert protocol.u16(b'\xff\xff') == 0xFFFF
    assert protocol.i16(b'\xff\xff') == -1
    assert protocol.u32(b'\x00\x00\x01\x00') == 256
    assert protocol.f64(struct.pack('!d', 1.5)) == 1.5
    assert protocol.chars(b'ab\0\0\xff', 0, 5) == 'ab\0\0�'.strip('\0')


@pytest.mark.parametrize('decode, args', [
    (protocol.i16, (b'\x01',)),
    (protocol.u16, (b'',)),
    (protocol.u32, (b'\x00\x00\x00', 0)),
    (protocol.f64, (b'\x00' * 8, 1)),
    (protocol.u32, (b'\x00' * 8, -1)),
])
def test_short_buffer_is_protocol_error_not_struct_error(decode, args):
    """REGRESSION: short buffers raised struct.error."""
    with pytest.raises(ProtocolError):
        decode(*args)


def test_chars_out_of_range_is_protocol_error():
    with pytest.raises(ProtocolError):
        protocol.chars(b'abc', 1, 3)


@pytest.mark.parametrize('decode', [
    protocol.decode_config,
    protocol.decode_channel_info,
    protocol.decode_channel_span,
    protocol.decode_channel_text,
    protocol.decode_measurement_header,
])
def test_truncated_packets_are_protocol_errors(decode):
    with pytest.raises(ProtocolError):
        decode(b'\x00' * 9)


def test_decode_config():
    assert protocol.decode_config(config_packet()) == ('DXS-100', 7, 2)


def test_absurd_channel_count_is_refused():
    """REGRESSION: a corrupt count made __init__ issue up to 2**32 queries."""
    with pytest.raises(ProtocolError):
        Daxus(connection=FakeDevice(config=config_packet(wave=0x10000)))


@pytest.mark.parametrize('length', [0, 1, protocol.MAX_MEASUREMENT_PAYLOAD + 3,
                                    0xFFFFFFFF])
def test_measurement_length_is_bounded(length):
    """REGRESSION: the payload length was trusted unchecked (a length of 0 or
    1 asked for a negative read; 0xFFFFFFFF asked for 4 GiB)."""
    header = measurement_packets([1], length=length)[0]
    with pytest.raises(ProtocolError):
        protocol.decode_measurement_header(header)


def test_short_measurement_payload_is_protocol_error():
    with pytest.raises(ProtocolError):
        protocol.decode_measurements(b'\x00\x01\x00', 2)
    with pytest.raises(ProtocolError):
        protocol.decode_measurements(b'', -1)


def test_session_with_partial_reads():
    device = FakeDevice(measurements=[measurement_packets([30000, -30000])])
    with Daxus(connection=device) as daxus:
        assert daxus.name == 'DXS-100'
        assert [c.label for c in daxus.channels] == ['pressure', 'temp']
        assert daxus.channels[0].units == 'psi'
        assert daxus.channels[1].channel_id == 102
        assert '"slot_num": 1' in repr(daxus.channels[0])
        assert daxus.get_measurements() == {'pressure': 20.0, 'temp': 0.0}
    assert device.closed


def test_get_does_not_read_past_the_requested_size():
    """REGRESSION: get(n) called recv(n) repeatedly and could swallow the
    start of the next response."""
    device = FakeDevice(chunk=1000)
    daxus = Daxus(connection=device)
    device.pending += b'abcdef'
    assert daxus.get(4) == b'abcd'
    assert daxus.get(2) == b'ef'


def test_get_raises_on_eof_instead_of_looping():
    """REGRESSION: recv() returning b'' at EOF made get() spin forever."""
    device = FakeDevice(measurements=[measurement_packets([1, 2])[:1]])
    daxus = Daxus(connection=device)
    with pytest.raises(ConnectionError):
        daxus.get_measurements()


def test_fewer_samples_than_channels_reported():
    device = FakeDevice(measurements=[measurement_packets([5], reported=9)])
    daxus = Daxus(connection=device)
    with pytest.raises(ProtocolError):
        daxus.get_measurements()


def test_scope_mode_not_implemented():
    daxus = Daxus(connection=FakeDevice())
    with pytest.raises(NotImplementedError):
        daxus.set_mode('scope')
