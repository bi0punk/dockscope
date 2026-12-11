from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from dockscope.docker_ops import (
    ContainerActionError,
    ContainerNotFoundError,
    DockerNotAvailableError,
    ReadOnlyModeError,
    _container_to_info,
    _map_port,
    _parse_stats,
    container_action,
    get_container_details,
    get_container_logs,
    get_container_stats,
    list_containers,
    stream_container_logs,
)
from dockscope.models import ContainerInfo, PortMapping


def make_attrs(
    *,
    name: str = "web",
    status: str = "running",
    image: str = "nginx:latest",
    labels: dict | None = None,
    container_id: str = "abcdef1234567890",
    health: str | None = None,
    ports: dict | None = None,
) -> dict:
    state = {"Status": status}
    if health:
        state["Health"] = {"Status": health}
    return {
        "Id": container_id,
        "State": state,
        "Config": {"Image": image, "Labels": labels or {}},
        "NetworkSettings": {"Ports": ports or {}},
        "Created": "2026-12-11T00:00:00Z",
    }


class FakeContainer:
    def __init__(
        self,
        name: str,
        attrs: dict | None = None,
        logs: bytes = b"",
        log_chunks: list[bytes] | None = None,
        stats: dict | None = None,
    ) -> None:
        self.name = name
        self.attrs = attrs or {}
        self.id = self.attrs.get("Id", "")
        self._logs = logs
        self._log_chunks = log_chunks or []
        self._stats = stats or {}
        self.action: str | None = None
        self.reloaded = False

    def reload(self) -> None:
        self.reloaded = True

    def logs(self, **kwargs):
        if kwargs.get("stream"):
            return iter(self._log_chunks)
        return self._logs

    def stats(self, stream: bool = False) -> dict:
        return self._stats

    def start(self) -> None:
        self.action = "start"

    def stop(self) -> None:
        self.action = "stop"

    def restart(self) -> None:
        self.action = "restart"


class TestMapPort:
    def test_no_host_config(self) -> None:
        assert _map_port("8080/tcp", None) == [PortMapping(container_port="8080/tcp")]

    def test_empty_host_config(self) -> None:
        assert _map_port("8080/tcp", []) == [PortMapping(container_port="8080/tcp")]

    def test_with_host_config(self) -> None:
        result = _map_port("8080/tcp", [{"HostIp": "0.0.0.0", "HostPort": "8080"}])
        assert result == [
            PortMapping(container_port="8080/tcp", host_ip="0.0.0.0", host_port="8080")
        ]

    def test_multiple_host_configs(self) -> None:
        result = _map_port(
            "8080/tcp",
            [
                {"HostIp": "0.0.0.0", "HostPort": "8080"},
                {"HostIp": "::", "HostPort": "8080"},
            ],
        )
        assert result == [
            PortMapping(container_port="8080/tcp", host_ip="0.0.0.0", host_port="8080"),
            PortMapping(container_port="8080/tcp", host_ip="::", host_port="8080"),
        ]


class TestContainerToInfo:
    def test_basic(self) -> None:
        info = _container_to_info(FakeContainer("my_app", make_attrs()))
        assert info.name == "my_app"
        assert info.state == "running"
        assert info.image == "nginx:latest"
        assert info.container_id == "abcdef1234567890"
        assert info.short_id == "abcdef123456"
        assert info.ports == []

    def test_with_ports_and_compose(self) -> None:
        attrs = make_attrs(
            labels={
                "com.docker.compose.project": "lab",
                "com.docker.compose.service": "web",
            },
            health="healthy",
            ports={"80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]},
        )
        info = _container_to_info(FakeContainer("web", attrs))
        assert info.ports == [
            PortMapping(container_port="80/tcp", host_ip="0.0.0.0", host_port="8080")
        ]
        assert info.health == "healthy"
        assert info.compose_project == "lab"
        assert info.compose_service == "web"
        assert info.compose_label == "lab/web"

    def test_no_state(self) -> None:
        info = _container_to_info(FakeContainer("test", {}))
        assert info.state == "unknown"
        assert info.image == "unknown"
        assert info.short_id == "-"
        assert info.compose_label == "-"

    def test_none_ports(self) -> None:
        info = _container_to_info(FakeContainer("test", make_attrs(ports=None)))
        assert info.ports == []


class TestContainerInfo:
    def test_format_ports(self) -> None:
        info = ContainerInfo(name="test", state="running", image="alpine")
        assert info.format_ports() == "No ports exposed"

    def test_matches(self) -> None:
        info = ContainerInfo(
            name="web",
            state="running",
            image="nginx:latest",
            compose_project="lab",
            compose_service="web",
        )
        assert info.matches("nginx")
        assert info.matches("LAB")
        assert info.matches("running")
        assert not info.matches("postgres")
        assert info.matches("  ")


class TestListContainers:
    @patch("dockscope.docker_ops.docker.from_env")
    def test_success(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.list.return_value = [FakeContainer("web", make_attrs())]

        result = list_containers()
        assert [container.name for container in result] == ["web"]
        client.close.assert_called_once()

    @patch("dockscope.docker_ops.docker.from_env")
    def test_docker_not_available(self, mock_from_env: MagicMock) -> None:
        from docker.errors import DockerException

        mock_from_env.side_effect = DockerException("connection failed")
        with pytest.raises(DockerNotAvailableError):
            list_containers()

    @patch("dockscope.docker_ops.docker.from_env")
    def test_passes_all_flag(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.list.return_value = []

        list_containers(show_all=True)
        client.containers.list.assert_called_with(all=True)
        list_containers(show_all=False)
        client.containers.list.assert_called_with(all=False)

    @patch("dockscope.docker_ops.docker.from_env")
    def test_filters(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.list.return_value = [
            FakeContainer("web", make_attrs(name="web", image="nginx:latest")),
            FakeContainer(
                "db",
                make_attrs(
                    name="db",
                    image="postgres:16",
                    status="exited",
                    labels={"com.docker.compose.project": "lab"},
                ),
            ),
        ]

        assert [c.name for c in list_containers(query="nginx")] == ["web"]
        assert [c.name for c in list_containers(state="exited")] == ["db"]
        assert [c.name for c in list_containers(name="WEB")] == ["web"]
        assert [c.name for c in list_containers(image="postgres")] == ["db"]
        assert [c.name for c in list_containers(compose_project="lab")] == ["db"]


class TestGetContainerDetails:
    @patch("dockscope.docker_ops.docker.from_env")
    def test_success(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        fake = FakeContainer("my_app", make_attrs(status="exited"))
        client.containers.get.return_value = fake

        info = get_container_details("my_app")
        assert info.name == "my_app"
        assert info.state == "exited"
        assert fake.reloaded

    @patch("dockscope.docker_ops.docker.from_env")
    def test_not_found(self, mock_from_env: MagicMock) -> None:
        from docker.errors import NotFound

        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.get.side_effect = NotFound("not found")

        with pytest.raises(ContainerNotFoundError):
            get_container_details("ghost")


class TestLogs:
    @patch("dockscope.docker_ops.docker.from_env")
    def test_get_logs(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.get.return_value = FakeContainer("web", logs=b"line1\nline2\n")

        assert get_container_logs("web", tail=10) == "line1\nline2\n"

    @patch("dockscope.docker_ops.docker.from_env")
    def test_stream_logs(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.get.return_value = FakeContainer(
            "web", log_chunks=[b"a\n", b"b\n"]
        )

        assert list(stream_container_logs("web", tail=2)) == ["a\n", "b\n"]

    @patch("dockscope.docker_ops.docker.from_env")
    def test_logs_not_found(self, mock_from_env: MagicMock) -> None:
        from docker.errors import NotFound

        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.get.side_effect = NotFound("not found")

        with pytest.raises(ContainerNotFoundError):
            get_container_logs("ghost")


class TestStats:
    def test_parse_stats(self) -> None:
        payload = {
            "cpu_stats": {
                "cpu_usage": {"total_usage": 300, "percpu_usage": [100, 100, 100]},
                "system_cpu_usage": 1000,
                "online_cpus": 3,
            },
            "precpu_stats": {
                "cpu_usage": {"total_usage": 100},
                "system_cpu_usage": 400,
            },
            "memory_stats": {
                "usage": 200 * 1024 * 1024,
                "limit": 1024 * 1024 * 1024,
                "stats": {"cache": 50 * 1024 * 1024},
            },
            "networks": {"eth0": {"rx_bytes": 1000, "tx_bytes": 2000}},
            "blkio_stats": {
                "io_service_bytes_recursive": [
                    {"op": "Read", "value": 3000},
                    {"op": "Write", "value": 4000},
                ]
            },
            "pids_stats": {"current": 7},
        }
        stats = _parse_stats(payload)
        assert stats.cpu_percent == pytest.approx(100.0)
        assert stats.memory_usage == 150 * 1024 * 1024
        assert stats.memory_limit == 1024 * 1024 * 1024
        assert stats.memory_percent == pytest.approx(14.648, rel=1e-3)
        assert stats.network_rx == 1000
        assert stats.network_tx == 2000
        assert stats.block_read == 3000
        assert stats.block_write == 4000
        assert stats.pids == 7

    def test_parse_stats_empty(self) -> None:
        stats = _parse_stats({})
        assert stats.cpu_percent == 0.0
        assert stats.memory_usage == 0
        assert stats.network_rx == 0
        assert stats.pids == 0

    @patch("dockscope.docker_ops.docker.from_env")
    def test_get_stats(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.get.return_value = FakeContainer(
            "web", stats={"pids_stats": {"current": 2}}
        )
        stats = get_container_stats("web")
        assert stats.pids == 2


class TestActions:
    def test_read_only_blocks_actions(self) -> None:
        with pytest.raises(ReadOnlyModeError):
            container_action("web", "restart")

    def test_unsupported_action(self) -> None:
        with pytest.raises(ValueError, match="Unsupported action"):
            container_action("web", "remove", allow_actions=True)

    @patch("dockscope.docker_ops.docker.from_env")
    def test_action_success(self, mock_from_env: MagicMock) -> None:
        client = MagicMock()
        mock_from_env.return_value = client
        fake = FakeContainer("web", make_attrs())
        client.containers.get.return_value = fake

        info = container_action("web", "restart", allow_actions=True)
        assert fake.action == "restart"
        assert fake.reloaded
        assert info.name == "web"

    @patch("dockscope.docker_ops.docker.from_env")
    def test_action_not_found(self, mock_from_env: MagicMock) -> None:
        from docker.errors import NotFound

        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.get.side_effect = NotFound("not found")

        with pytest.raises(ContainerNotFoundError):
            container_action("ghost", "start", allow_actions=True)

    @patch("dockscope.docker_ops.docker.from_env")
    def test_action_docker_error(self, mock_from_env: MagicMock) -> None:
        from docker.errors import DockerException

        client = MagicMock()
        mock_from_env.return_value = client
        client.containers.get.side_effect = DockerException("boom")

        with pytest.raises(ContainerActionError):
            container_action("web", "start", allow_actions=True)
