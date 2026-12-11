from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PortMapping:
    """A single host-to-container port mapping."""

    container_port: str
    host_ip: str | None = None
    host_port: str | None = None

    def __str__(self) -> str:
        if self.host_ip and self.host_port:
            return f"{self.host_ip}:{self.host_port} -> {self.container_port}"
        return self.container_port


@dataclass
class ContainerInfo:
    """Read-only snapshot of a Docker container."""

    name: str
    state: str
    image: str
    ports: list[PortMapping] = field(default_factory=list)
    status: str = ""
    container_id: str = ""
    health: str = ""
    compose_project: str = ""
    compose_service: str = ""
    created: str = ""

    @property
    def short_id(self) -> str:
        return self.container_id[:12] if self.container_id else "-"

    @property
    def health_label(self) -> str:
        return self.health or "-"

    @property
    def compose_label(self) -> str:
        if self.compose_project and self.compose_service:
            return f"{self.compose_project}/{self.compose_service}"
        return self.compose_project or self.compose_service or "-"

    def format_ports(self) -> str:
        if not self.ports:
            return "No ports exposed"
        return ", ".join(str(port) for port in self.ports)

    def matches(self, query: str) -> bool:
        """Case-insensitive match over name, image, state and compose labels."""

        needle = query.strip().lower()
        if not needle:
            return True
        haystack = " ".join(
            [
                self.name,
                self.image,
                self.state,
                self.status,
                self.health,
                self.compose_project,
                self.compose_service,
            ]
        ).lower()
        return needle in haystack


@dataclass(frozen=True)
class ContainerStats:
    """Normalized `docker stats` sample."""

    cpu_percent: float = 0.0
    memory_usage: int = 0
    memory_limit: int = 0
    memory_percent: float = 0.0
    network_rx: int = 0
    network_tx: int = 0
    block_read: int = 0
    block_write: int = 0
    pids: int = 0

    def as_dict(self) -> dict[str, float | int]:
        return {
            "cpu_percent": round(self.cpu_percent, 2),
            "memory_usage": self.memory_usage,
            "memory_limit": self.memory_limit,
            "memory_percent": round(self.memory_percent, 2),
            "network_rx": self.network_rx,
            "network_tx": self.network_tx,
            "block_read": self.block_read,
            "block_write": self.block_write,
            "pids": self.pids,
        }
