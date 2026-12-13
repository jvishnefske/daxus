"""Daxus DXS-100 Data acquisition single point capture package"""
from ._daxus import Daxus
from .protocol import ProtocolError

__all__ = ['Daxus', 'ProtocolError']
__version__ = '1.0'
