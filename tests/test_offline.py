"""No test reaches the internet (tests/conftest.py): neither a name is looked up nor an address connected to."""
import socket

import pytest


def test_no_name_is_looked_up():
    with pytest.raises(socket.gaierror, match="no test may reach the internet: celestrak.org"):
        socket.getaddrinfo("celestrak.org", 443)


def test_no_address_is_connected_to():
    with socket.socket() as line, pytest.raises(ConnectionRefusedError, match="no test may reach the internet: 192.0.2.1"):
        line.settimeout(1)
        line.connect(("192.0.2.1", 80))   # RFC 5737: an address nobody holds
