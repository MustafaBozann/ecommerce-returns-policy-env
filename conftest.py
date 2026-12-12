import pytest

from env.simulator import NexOpsEnv


@pytest.fixture
def env() -> NexOpsEnv:
    return NexOpsEnv()
