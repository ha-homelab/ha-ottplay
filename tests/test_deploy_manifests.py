"""Keep the shipped player manifests runnable as written.

The manifests are documentation that a user is expected to copy and edit, so the
failure mode is silent: a manifest that cannot start still looks plausible. These
checks cover the two mistakes that are easy to make and hard to see — dropping the
binary name when overriding the command, and listing no ancestor at all, which
mounts no embed route.
"""

from pathlib import Path

import pytest
import yaml

DEPLOY = Path(__file__).parents[1] / "deploy"
MAX_ANCESTORS = 8


def compose_service() -> dict:
    document = yaml.safe_load((DEPLOY / "docker-compose.yaml").read_text(encoding="utf-8"))
    return document["services"]["ottplay"]


def k8s_player_container() -> dict:
    # The file holds a Deployment plus a Service and an Ingress.
    documents = list(
        yaml.safe_load_all((DEPLOY / "ottplay-player.yaml").read_text(encoding="utf-8"))
    )
    deployment = next(d for d in documents if d and d.get("kind") == "Deployment")
    return deployment["spec"]["template"]["spec"]["containers"][0]


def embed_ancestors(argv: list[str]) -> list[str]:
    return [argv[index + 1] for index, value in enumerate(argv) if value == "--embed-ancestor"]


@pytest.mark.parametrize("loader", [compose_service, k8s_player_container])
def test_command_names_the_binary(loader):
    # The image sets its own entrypoint and default command. Overriding the
    # command drops the default, so a bare `--port 8080` starts nothing.
    argv = loader()["command"] if loader is compose_service else loader()["args"]
    assert argv[0] == "./ottplay-server", argv


@pytest.mark.parametrize("loader", [compose_service, k8s_player_container])
def test_ancestors_are_bounded_exact_origins(loader):
    argv = loader()["command"] if loader is compose_service else loader()["args"]
    ancestors = embed_ancestors(argv)
    assert ancestors, "no --embed-ancestor means the embed route is not mounted"
    assert len(ancestors) <= MAX_ANCESTORS
    for origin in ancestors:
        assert origin.startswith(("http://", "https://")), origin
        assert not origin.endswith("/"), origin
        assert origin.count("/") == 2, origin


def test_compose_runs_the_player_read_only():
    # The player keeps its profile in the browser, not on disk, so a writable
    # root would be an unnecessary grant.
    service = compose_service()
    assert service.get("read_only") is True
    assert service.get("tmpfs"), "a read-only root needs a writable /tmp"


def test_compose_publishes_the_port_the_integration_addresses():
    ports = compose_service()["ports"]
    assert any(str(port).endswith(":8080") for port in ports), ports
