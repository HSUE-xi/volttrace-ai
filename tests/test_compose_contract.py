from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_PATH = REPO_ROOT / "compose.yaml"
KEY_VOLUMES = frozenset({"dbkeys", "brokerkeys", "writerkeys", "readerkeys", "apikeys"})


@pytest.fixture(scope="module")
def compose_data() -> dict[str, Any]:
    data = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _parse_volume(entry: str | dict[str, Any]) -> tuple[str, str, bool]:
    if isinstance(entry, str):
        parts = entry.split(":")
        source = parts[0] if parts else ""
        target = parts[1] if len(parts) > 1 else ""
        options = parts[2].split(",") if len(parts) > 2 else []
        return source, target, "ro" in options
    if isinstance(entry, dict):
        return (
            str(entry.get("source", "")),
            str(entry.get("target", "")),
            bool(entry.get("read_only", False)),
        )
    raise AssertionError(f"Unsupported volume definition: {entry!r}")


def _service_network_names(service: dict[str, Any]) -> set[str]:
    networks = service.get("networks")
    if isinstance(networks, list):
        return {str(name) for name in networks}
    if isinstance(networks, dict):
        return {str(name) for name in networks}
    return set()


def test_no_host_network_or_published_ports(compose_data: dict[str, Any]) -> None:
    services = compose_data["services"]
    assert isinstance(services, dict) and services

    for name, service in services.items():
        assert isinstance(service, dict), f"service {name!r} must be a mapping"
        network_mode = str(service.get("network_mode") or "").strip().lower()
        assert network_mode != "host", f"service {name!r} must not use host network"
        assert "host" not in {
            net.lower() for net in _service_network_names(service)
        }, f"service {name!r} must not attach to host network"
        assert not service.get("ports"), f"service {name!r} must not publish ports"


def test_networks_are_internal(compose_data: dict[str, Any]) -> None:
    networks = compose_data["networks"]
    assert isinstance(networks, dict)
    assert {"devices", "storage"}.issubset(networks)

    for name, cfg in networks.items():
        assert isinstance(cfg, dict), f"network {name!r} must be a mapping"
        assert cfg.get("internal") is True, f"network {name!r} must be internal"


def test_init_has_no_network(compose_data: dict[str, Any]) -> None:
    init = compose_data["services"]["init"]
    assert init.get("network_mode") == "none"
    assert not init.get("networks")


@pytest.mark.parametrize(
    ("service_name", "expected_volume"),
    [
        ("consumer", "writerkeys"),
        ("verify", "readerkeys"),
        ("probe", "readerkeys"),
        ("api", "apikeys"),
    ],
)
def test_key_volume_isolation_and_read_only(
    compose_data: dict[str, Any],
    service_name: str,
    expected_volume: str,
) -> None:
    service = compose_data["services"][service_name]
    volumes = service.get("volumes") or []
    mounts = [_parse_volume(entry) for entry in volumes]
    key_mounts = [
        (source, read_only) for source, _, read_only in mounts if source in KEY_VOLUMES
    ]

    assert {source for source, _ in key_mounts} == {expected_volume}
    assert all(read_only for _, read_only in key_mounts)


@pytest.mark.parametrize("name", ["verify", "probe", "api"])
def test_verify_uses_only_test_profile(compose_data: dict[str, Any], name: str) -> None:
    assert compose_data["services"][name].get("profiles") == ["test"]


def test_consumer_waits_for_db_and_broker_healthy(compose_data: dict[str, Any]) -> None:
    services = compose_data["services"]
    depends_on = services["consumer"].get("depends_on")
    assert isinstance(depends_on, dict)

    for dependency in ("db", "broker"):
        assert dependency in depends_on
        dep_cfg = depends_on[dependency]
        assert isinstance(dep_cfg, dict)
        assert dep_cfg.get("condition") == "service_healthy"
        healthcheck = services[dependency].get("healthcheck")
        assert isinstance(healthcheck, dict) and healthcheck.get("test")
