"""
Unofficial library to read single shot data from
DXS-100 Daxis Data Acquisition Device
"""
from __future__ import division, print_function
import json
import socket
import struct
import logging

from .protocol import (
    CHANNEL_INFO_SIZE,
    CHANNEL_SPAN_SIZE,
    CHANNEL_TEXT_SIZE,
    CONFIG_SIZE,
    HEARTBEAT_SIZE,
    MAX_CHANNELS,
    MEASUREMENT_HEADER_SIZE,
    ProtocolError,
    chars,
    decode_channel_info,
    decode_channel_span,
    decode_channel_text,
    decode_config,
    decode_measurement_header,
    decode_measurements,
    f64,
    i16,
    u16,
    u32,
)

# The field decoders moved to daxus.protocol; keep importing them from here
# working for existing callers.
__all__ = [
    'Daxus', 'ProtocolError', 'chars', 'f64', 'i16', 'u16', 'u32',
]


class _DaxusChannel:
    def __init__(self, daxus, channel_num):
        self.span_steps = 60000
        self.connection = daxus
        self.channel_num = channel_num
        # send query packet
        self.connection.send(0x80000100, [4, channel_num])
        self.channel_id, self.slot_num = decode_channel_info(
            self.connection.get(CHANNEL_INFO_SIZE))
        # query chanel
        self.connection.send(0x80000104, [4, channel_num])
        self.span_top, self.span_bottom, self.attenuation_code = \
            decode_channel_span(self.connection.get(CHANNEL_SPAN_SIZE))
        self.connection.send(0x8000010c, [4, channel_num])
        self.units, self.label = decode_channel_text(
            self.connection.get(CHANNEL_TEXT_SIZE))

    def __repr__(self):
        return json.dumps({
            'channel_label': self.label,
            'channel_num': self.channel_num,
            'channel_id': self.channel_id,
            'slot_num': self.slot_num,
            'span_top': self.span_top,
            'span_bottom': self.span_bottom,
            'attenuation_code': self.attenuation_code,
            'units': self.units
        })

    @property
    def gain(self):
        return (self.span_top - self.span_bottom) / self.span_steps

    @property
    def center(self):
        return (self.span_top - self.span_bottom) / 2

    def scaled_value(self, raw_value):
        return self.gain * raw_value + self.center


class Daxus:
    def __init__(self, ip: str = '', port=2864, connection=None):
        """Connect to a DXS-100 and read its configuration.

        :param ip: device address (ignored when ``connection`` is given)
        :param port: device TCP port
        :param connection: an already-connected socket-like object
            (``recv``/``send``/``settimeout``/``close``); for tests or
            for callers that manage the socket themselves
        """
        self.logger = logging.getLogger(__name__)
        self.timeout = 1
        if connection is None:
            connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            connection.settimeout(self.timeout)
            connection.connect((ip, port))
        else:
            connection.settimeout(self.timeout)
        self.connection = connection

        self.flush()
        self.heartbeat()
        self.set_mode('realtime')
        self.flush()
        self.name, self.channel_max, _ = self.get_config()
        if self.channel_max > MAX_CHANNELS:
            # Each channel costs three round trips; refuse a corrupt count
            # rather than issue billions of queries.
            raise ProtocolError(f'config reports {self.channel_max} channels')
        self.channels = []
        self.flush()
        for c in range(1, self.channel_max + 1):
            _ = _DaxusChannel(self, c)
            self.channels.append(_)
            print(_)

    def get(self, size=448):
        """Read exactly ``size`` bytes.

        Raises ConnectionError if the device closes the connection first
        (``recv`` returning no data) instead of looping forever.
        """
        data = bytearray()
        while len(data) < size:
            # Ask only for what is still missing so the next response's
            # bytes are never consumed as part of this one.
            chunk = self.connection.recv(size - len(data))
            if not chunk:
                raise ConnectionError(
                    f'connection closed after {len(data)} of {size} bytes')
            data += chunk
        return bytes(data)

    def flush(self):
        self.connection.settimeout(0)
        try:
            _ = self.connection.recv(1024)
        except BlockingIOError:
            pass  # no data avaliable
        else:
            if len(_) > 0:
                print(f'flushed {len(_)}')
        self.connection.settimeout(self.timeout)

    def set_mode(self, mode: str):
        """0 for real time, 1 for scope"""
        mode_code = {'realtime': 0, 'scope': 1}[mode]
        if mode_code != 0:
            raise NotImplementedError
        self.send(0x9, [0x4, mode_code])
        # no response

    def get_measurements(self):
        # request acquisition.
        self.send(0x80000014)
        reported, payload_len = decode_measurement_header(
            self.get(MEASUREMENT_HEADER_SIZE))
        num_chan = min(reported, len(self.channels))
        data = self.get(payload_len)
        self.logger.debug(f'sample received channels:{num_chan}'
                          f' payload{payload_len} len{len(data)}')
        raw_values = decode_measurements(data, num_chan)
        return {
            channel.label: channel.scaled_value(raw)
            for channel, raw in zip(self.channels, raw_values)
        }

    def get_config(self):
        self.send(0x80000001)  # request system status, including name
        name, wave, channels = decode_config(self.get(CONFIG_SIZE))
        self.logger.debug(f'config {name} {wave} {channels}')
        return name, wave, channels

    def heartbeat(self):
        """Send a 4 byte heartbeat packet to determine link state."""
        self.send(0x80000010)
        self.get(HEARTBEAT_SIZE)

    def send(self, type_, arguments=(0,)):
        """send packet type, and arguments as 32 bit unsigned numbers."""
        self.connection.send(
            struct.pack("!L" + "L" * len(arguments), type_, *arguments)
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.connection.close()
        print("closed Daxus socket")


def test_daxus():
    logging.basicConfig(level=logging.DEBUG)
    with Daxus('127.0.0.1', 2864) as d:
        d.set_mode('realtime')
        for i in range(3):
            logging.info(d.get_measurements())
    print("complete")
