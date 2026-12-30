import socket
from contextlib import closing
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from tokenusage.server import serve


@pytest.fixture
def address():
    server = serve(0, lambda: {"claude": {}})
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_the_answer_is_json(address):
    with urlopen(f"{address}/usage", timeout=10) as answer:
        assert answer.headers["Content-Type"] == "application/json"
        assert answer.read() == b'{"claude": {}}'


@pytest.mark.parametrize("path", ["/", "/usage/", "/usage/../checks.json", "/checks.json"])
def test_there_is_no_other_page(address, path):
    with pytest.raises(HTTPError) as error, closing(urlopen(address + path, timeout=10)):
        pass
    assert error.value.code == 404
    error.value.close()


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_nothing_can_be_changed(address, method):
    request = Request(f"{address}/usage", data=b"{}", method=method)
    with pytest.raises(HTTPError) as error, closing(urlopen(request, timeout=10)):
        pass
    assert error.value.code == 501
    error.value.close()


def test_a_silent_connection_does_not_block_the_next_one(address):
    host, port = address.removeprefix("http://").split(":")
    with (
        socket.create_connection((host, int(port))),
        urlopen(f"{address}/usage", timeout=10) as answer,
    ):
        assert answer.status == 200
