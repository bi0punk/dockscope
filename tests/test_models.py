from __future__ import annotations

from dockscope.models import ContainerInfo, ContainerStats, PortMapping


def test_port_mapping_str() -> None:
    assert str(PortMapping(container_port="80/tcp")) == "80/tcp"
    assert (
        str(PortMapping(container_port="80/tcp", host_ip="0.0.0.0", host_port="8080"))
        == "0.0.0.0:8080 -> 80/tcp"
    )


def test_container_info_labels_and_short_id() -> None:
    info = ContainerInfo(
        name="web",
        state="running",
        image="nginx:latest",
        container_id="abcdef1234567890",
        health="healthy",
        compose_project="lab",
        compose_service="web",
    )
    assert info.short_id == "abcdef123456"
    assert info.health_label == "healthy"
    assert info.compose_label == "lab/web"


def test_container_info_empty_labels() -> None:
    info = ContainerInfo(name="web", state="exited", image="alpine")
    assert info.short_id == "-"
    assert info.health_label == "-"
    assert info.compose_label == "-"
    assert info.format_ports() == "No ports exposed"


def test_container_info_format_ports() -> None:
    info = ContainerInfo(
        name="web",
        state="running",
        image="nginx",
        ports=[
            PortMapping(container_port="80/tcp", host_ip="0.0.0.0", host_port="8080"),
            PortMapping(container_port="443/tcp", host_ip="::", host_port="8443"),
        ],
    )
    assert "0.0.0.0:8080 -> 80/tcp" in info.format_ports()
    assert "::8443 -> 443/tcp" in info.format_ports()


def test_container_info_matches() -> None:
    info = ContainerInfo(
        name="web",
        state="running",
        image="nginx:latest",
        health="healthy",
        compose_project="lab",
        compose_service="web",
    )
    assert info.matches("nginx")
    assert info.matches("LAB")
    assert info.matches("healthy")
    assert info.matches("  ")
    assert not info.matches("postgres")


def test_container_stats_as_dict() -> None:
    stats = ContainerStats(
        cpu_percent=12.345,
        memory_usage=1024,
        memory_limit=2048,
        memory_percent=50.0,
        network_rx=10,
        network_tx=20,
        block_read=30,
        block_write=40,
        pids=2,
    )
    data = stats.as_dict()
    assert data["cpu_percent"] == 12.35
    assert data["memory_usage"] == 1024
    assert data["pids"] == 2
