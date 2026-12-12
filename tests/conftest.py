import pytest

from kabu_reorder.client import KabuClient
from kabu_reorder.config import Config
from kabu_reorder.store import Store

from .mock_kabu_server import MockKabu


@pytest.fixture
def mock():
    server = MockKabu().start()
    yield server
    server.stop()


@pytest.fixture
def cfg():
    return Config(api_password="test")


@pytest.fixture
def client(mock):
    return KabuClient(mock.base_url, "test", min_interval=0)


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()
