import pytest

from ctower.audit import AuditLog
from ctower.orchestrator import Orchestrator
from ctower.scenario import build_scenario
from ctower.tools import ToolClient, build_servers


@pytest.fixture
def servers():
    return build_servers(build_scenario("crisis"))


@pytest.fixture
def audit():
    return AuditLog()


@pytest.fixture(scope="session")
def crisis():
    return Orchestrator("crisis").run()


def client(servers, audit, allowed, actor="tester"):
    return ToolClient(servers, set(allowed), actor, audit)
