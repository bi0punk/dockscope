from __future__ import annotations

from collections.abc import Iterator

import docker
from docker.errors import DockerException, NotFound
from docker.models.containers import Container

from .models import ContainerInfo, ContainerStats, PortMapping

ALLOWED_ACTIONS = ("start", "stop", "restart")


class DockerNotAvailableError(Exception):
    """Docker daemon unavailable or unreachable."""


class ContainerNotFoundError(Exception):
    """Requested container does not exist."""


class ReadOnlyModeError(Exception):
    """An action was attempted while DockScope is in read-only mode."""


class ContainerActionError(Exception):
    """Docker rejected a container action."""


def _map_port(container_port: str, host_config: list[dict] | None) -> list[PortMapping]:
    if not host_config:
        return [PortMapping(container_port=container_port)]
    return [
        PortMapping(
            container_port=container_port,
            host_ip=entry.get("HostIp"),
            host_port=entry.get("HostPort"),
        )
        for entry in host_config
    ]


def _container_to_info(container: Container) -> ContainerInfo:
    attrs = container.attrs or {}
    state_data = attrs.get("State") or {}
    state = state_data.get("Status", "unknown")
    health = (state_data.get("Health") or {}).get("Status", "")
    config = attrs.get("Config") or {}
    labels = config.get("Labels") or {}
    image = config.get("Image", "unknown")
    ports_raw = (attrs.get("NetworkSettings") or {}).get("Ports") or {}
    ports = [
        mapping
        for container_port, host_config in ports_raw.items()
        for mapping in _map_port(container_port, host_config)
    ]
    return ContainerInfo(
        name=container.name,
        state=state,
        image=image,
        ports=ports,
        status=state_data.get("Status", state),
        container_id=attrs.get("Id", "") or getattr(container, "id", "") or "",
        health=health,
        compose_project=labels.get("com.docker.compose.project", ""),
        compose_service=labels.get("com.docker.compose.service", ""),
        created=attrs.get("Created", ""),
    )


def get_client() -> docker.DockerClient:
    try:
        client = docker.from_env()
        client.ping()
        return client
    except DockerException as exc:
        raise DockerNotAvailableError(
            "Cannot connect to Docker daemon. Is Docker running?"
        ) from exc


def list_containers(
    show_all: bool = True,
    *,
    query: str = "",
    state: str = "",
    name: str = "",
    image: str = "",
    compose_project: str = "",
) -> list[ContainerInfo]:
    """List containers and apply optional filters in a single pass."""

    client = None
    try:
        client = get_client()
        containers = client.containers.list(all=show_all)
        infos = [_container_to_info(container) for container in containers]
    except DockerException as exc:
        raise DockerNotAvailableError(f"Failed to list containers: {exc}") from exc
    finally:
        if client is not None:
            client.close()

    if query:
        infos = [info for info in infos if info.matches(query)]
    if state:
        infos = [info for info in infos if info.state == state]
    if name:
        needle = name.lower()
        infos = [info for info in infos if needle in info.name.lower()]
    if image:
        needle = image.lower()
        infos = [info for info in infos if needle in info.image.lower()]
    if compose_project:
        infos = [info for info in infos if info.compose_project == compose_project]
    return sorted(infos, key=lambda info: info.name.lower())


def get_container_details(name: str) -> ContainerInfo:
    client = None
    try:
        client = get_client()
        container = client.containers.get(name)
        container.reload()
        return _container_to_info(container)
    except NotFound as exc:
        raise ContainerNotFoundError(f"Container '{name}' not found") from exc
    except DockerException as exc:
        raise DockerNotAvailableError(
            f"Failed to inspect container '{name}': {exc}"
        ) from exc
    finally:
        if client is not None:
            client.close()


def get_container_logs(name: str, tail: int = 200) -> str:
    client = None
    try:
        client = get_client()
        container = client.containers.get(name)
        payload = container.logs(tail=tail, timestamps=True)
        if isinstance(payload, bytes):
            return payload.decode("utf-8", "replace")
        return str(payload)
    except NotFound as exc:
        raise ContainerNotFoundError(f"Container '{name}' not found") from exc
    except DockerException as exc:
        raise DockerNotAvailableError(
            f"Failed to read logs for '{name}': {exc}"
        ) from exc
    finally:
        if client is not None:
            client.close()


def stream_container_logs(name: str, tail: int = 200) -> Iterator[str]:
    """Yield decoded log chunks continuously (Docker follow mode)."""

    client = None
    try:
        client = get_client()
        container = client.containers.get(name)
        for chunk in container.logs(stream=True, follow=True, tail=tail, timestamps=True):
            yield chunk.decode("utf-8", "replace") if isinstance(chunk, bytes) else str(chunk)
    except NotFound as exc:
        raise ContainerNotFoundError(f"Container '{name}' not found") from exc
    except DockerException as exc:
        raise DockerNotAvailableError(
            f"Failed to follow logs for '{name}': {exc}"
        ) from exc
    finally:
        if client is not None:
            client.close()


def _parse_stats(payload: dict) -> ContainerStats:
    cpu = payload.get("cpu_stats") or {}
    previous_cpu = payload.get("precpu_stats") or {}
    cpu_usage = cpu.get("cpu_usage") or {}
    previous_usage = previous_cpu.get("cpu_usage") or {}
    cpu_delta = float(cpu_usage.get("total_usage", 0)) - float(
        previous_usage.get("total_usage", 0)
    )
    system_delta = float(cpu.get("system_cpu_usage", 0)) - float(
        previous_cpu.get("system_cpu_usage", 0)
    )
    online_cpus = (
        cpu.get("online_cpus")
        or len(cpu_usage.get("percpu_usage") or [])
        or 1
    )
    cpu_percent = (
        (cpu_delta / system_delta) * float(online_cpus) * 100.0
        if system_delta > 0 and cpu_delta > 0
        else 0.0
    )

    memory = payload.get("memory_stats") or {}
    memory_usage = int(memory.get("usage", 0) or 0)
    memory_limit = int(memory.get("limit", 0) or 0)
    cache = int((memory.get("stats") or {}).get("cache", 0) or 0)
    if cache:
        memory_usage = max(0, memory_usage - cache)
    memory_percent = (
        (memory_usage / memory_limit) * 100.0 if memory_limit > 0 else 0.0
    )

    networks = payload.get("networks") or {}
    network_rx = sum(int(item.get("rx_bytes", 0) or 0) for item in networks.values())
    network_tx = sum(int(item.get("tx_bytes", 0) or 0) for item in networks.values())

    block_read = 0
    block_write = 0
    for item in (payload.get("blkio_stats") or {}).get(
        "io_service_bytes_recursive"
    ) or []:
        operation = str(item.get("op", "")).lower()
        value = int(item.get("value", 0) or 0)
        if operation == "read":
            block_read += value
        elif operation == "write":
            block_write += value

    pids = int((payload.get("pids_stats") or {}).get("current", 0) or 0)

    return ContainerStats(
        cpu_percent=max(0.0, cpu_percent),
        memory_usage=memory_usage,
        memory_limit=memory_limit,
        memory_percent=max(0.0, memory_percent),
        network_rx=network_rx,
        network_tx=network_tx,
        block_read=block_read,
        block_write=block_write,
        pids=pids,
    )


def get_container_stats(name: str) -> ContainerStats:
    client = None
    try:
        client = get_client()
        container = client.containers.get(name)
        return _parse_stats(container.stats(stream=False) or {})
    except NotFound as exc:
        raise ContainerNotFoundError(f"Container '{name}' not found") from exc
    except DockerException as exc:
        raise DockerNotAvailableError(
            f"Failed to read stats for '{name}': {exc}"
        ) from exc
    finally:
        if client is not None:
            client.close()


def container_action(
    name: str,
    action: str,
    *,
    allow_actions: bool = False,
) -> ContainerInfo:
    """Run a mutating action only when explicitly enabled."""

    if not allow_actions:
        raise ReadOnlyModeError(
            "DockScope is read-only. Re-run with --allow-actions to mutate containers."
        )
    if action not in ALLOWED_ACTIONS:
        raise ValueError(
            f"Unsupported action '{action}'. Use one of: {', '.join(ALLOWED_ACTIONS)}"
        )

    client = None
    try:
        client = get_client()
        container = client.containers.get(name)
        getattr(container, action)()
        container.reload()
        return _container_to_info(container)
    except NotFound as exc:
        raise ContainerNotFoundError(f"Container '{name}' not found") from exc
    except DockerException as exc:
        raise ContainerActionError(
            f"Failed to {action} container '{name}': {exc}"
        ) from exc
    finally:
        if client is not None:
            client.close()
