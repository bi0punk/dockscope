from __future__ import annotations

import argparse
import json
import os
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from rich.console import Console
from rich.table import Table

from . import __version__
from .audit import AuditLog
from .docker_ops import (
    ContainerActionError,
    ContainerNotFoundError,
    DockerNotAvailableError,
    ReadOnlyModeError,
    container_action,
    get_container_logs,
    get_container_stats,
    list_containers,
    stream_container_logs,
)
from .formatting import human_bytes, human_percent
from .models import ContainerInfo

DEFAULT_TAIL = 200


def _add_audit_arg(parser: ArgumentParser) -> None:
    parser.add_argument(
        "--audit-log",
        type=Path,
        default=argparse.SUPPRESS,
        help=(
            "Ruta del JSONL de auditoría "
            "(default: DOCKSCOPE_AUDIT_LOG o ~/.local/state/dockscope/audit.jsonl)"
        ),
    )


def build_table(containers: list[ContainerInfo]) -> Table:
    table = Table(title="DockScope · containers")
    table.add_column("Name", style="cyan", no_wrap=True)
    table.add_column("State", style="magenta")
    table.add_column("Health", style="red")
    table.add_column("Image", style="green")
    table.add_column("Compose", style="blue")
    table.add_column("Ports", style="yellow")
    for container in containers:
        table.add_row(
            container.name,
            container.state,
            container.health_label,
            container.image,
            container.compose_label,
            container.format_ports(),
        )
    return table


def build_stats_table(name: str, stats) -> Table:
    table = Table(title=f"DockScope · stats · {name}")
    table.add_column("Metric", style="cyan", no_wrap=True)
    table.add_column("Value", style="green")
    table.add_row("CPU", human_percent(stats.cpu_percent))
    table.add_row(
        "Memory",
        f"{human_bytes(stats.memory_usage)} / {human_bytes(stats.memory_limit)} "
        f"({human_percent(stats.memory_percent)})",
    )
    table.add_row("Network RX", human_bytes(stats.network_rx))
    table.add_row("Network TX", human_bytes(stats.network_tx))
    table.add_row("Block read", human_bytes(stats.block_read))
    table.add_row("Block write", human_bytes(stats.block_write))
    table.add_row("PIDs", str(stats.pids))
    return table


def run_json(containers: list[ContainerInfo]) -> str:
    data = [
        {
            "name": container.name,
            "id": container.container_id,
            "short_id": container.short_id,
            "state": container.state,
            "status": container.status,
            "health": container.health,
            "image": container.image,
            "compose": {
                "project": container.compose_project,
                "service": container.compose_service,
            },
            "ports": [
                {
                    "container_port": port.container_port,
                    "host_ip": port.host_ip,
                    "host_port": port.host_port,
                }
                for port in container.ports
            ],
            "created": container.created,
        }
        for container in containers
    ]
    return json.dumps(data, indent=2, ensure_ascii=False)


def parse_args(argv: list[str] | None = None) -> Namespace:
    parser = ArgumentParser(
        prog="dockscope",
        description="Docker TUI and CLI. Read-only by default, with audit trail.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument("--json", action="store_true", help="Salida JSON para el listado")
    parser.add_argument(
        "--running",
        action="store_true",
        help="Mostrar solo contenedores en ejecución",
    )
    parser.add_argument(
        "--filter",
        default="",
        help="Filtro por nombre, imagen, estado o compose",
    )
    parser.add_argument(
        "--state",
        default="",
        help="Filtrar por estado exacto (running, exited...)",
    )
    parser.add_argument("--image", default="", help="Filtrar por subcadena de imagen")
    parser.add_argument("--compose", default="", help="Filtrar por proyecto compose exacto")
    _add_audit_arg(parser)

    subparsers = parser.add_subparsers(dest="command")

    logs_parser = subparsers.add_parser("logs", help="Ver logs de un contenedor")
    logs_parser.add_argument("name", help="Nombre o ID del contenedor")
    logs_parser.add_argument(
        "--tail",
        type=int,
        default=int(os.environ.get("DOCKSCOPE_LOG_TAIL", DEFAULT_TAIL)),
        help="Número de líneas (default: 200)",
    )
    logs_parser.add_argument("--follow", action="store_true", help="Seguir logs en vivo")
    _add_audit_arg(logs_parser)

    stats_parser = subparsers.add_parser("stats", help="Ver métricas de un contenedor")
    stats_parser.add_argument("name", help="Nombre o ID del contenedor")
    stats_parser.add_argument("--json", action="store_true", dest="stats_json")
    _add_audit_arg(stats_parser)

    action_parser = subparsers.add_parser("action", help="Iniciar, detener o reiniciar")
    action_parser.add_argument("name", help="Nombre o ID del contenedor")
    action_parser.add_argument("action", choices=["start", "stop", "restart"])
    action_parser.add_argument(
        "--allow-actions",
        action="store_true",
        help="Habilitar operaciones mutantes (por defecto es solo lectura)",
    )
    action_parser.add_argument(
        "--yes",
        action="store_true",
        help="No pedir confirmación interactiva",
    )
    _add_audit_arg(action_parser)

    return parser.parse_args(argv)


def _error(message: str) -> None:
    Console(stderr=True).print(f"[red]Error:[/red] {message}")


def _cmd_list(args: Namespace, audit: AuditLog) -> int:
    containers = list_containers(
        show_all=not args.running,
        query=args.filter,
        state=args.state,
        image=args.image,
        compose_project=args.compose,
    )
    audit.record(
        "list",
        detail={
            "running_only": args.running,
            "filter": args.filter,
            "state": args.state,
            "image": args.image,
            "compose": args.compose,
            "count": len(containers),
        },
    )
    console = Console()
    if not containers:
        console.print("[yellow]No containers found.[/yellow]")
        return 0
    if args.json:
        print(run_json(containers))
    else:
        console.print(build_table(containers))
    return 0


def _cmd_logs(args: Namespace, audit: AuditLog) -> int:
    if args.follow:
        audit.record("logs", target=args.name, detail={"tail": args.tail, "follow": True})
        try:
            for chunk in stream_container_logs(args.name, tail=args.tail):
                sys.stdout.write(chunk)
                sys.stdout.flush()
        except KeyboardInterrupt:
            return 0
        return 0

    text = get_container_logs(args.name, tail=args.tail)
    audit.record("logs", target=args.name, detail={"tail": args.tail, "follow": False})
    if text:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
    else:
        print("(sin logs)", file=sys.stderr)
    return 0


def _cmd_stats(args: Namespace, audit: AuditLog) -> int:
    stats = get_container_stats(args.name)
    audit.record("stats", target=args.name)
    if args.stats_json:
        print(json.dumps(stats.as_dict(), indent=2, ensure_ascii=False))
    else:
        Console().print(build_stats_table(args.name, stats))
    return 0


def _cmd_action(args: Namespace, audit: AuditLog) -> int:
    if not args.allow_actions:
        _error(
            "DockScope está en modo solo lectura. Usa --allow-actions para mutar contenedores."
        )
        return 1
    if not args.yes:
        answer = input(f"¿{args.action} el contenedor '{args.name}'? [y/N] ").strip().lower()
        if answer not in {"y", "yes", "s", "si", "sí"}:
            print("Cancelado.", file=sys.stderr)
            return 0
    try:
        info = container_action(args.name, args.action, allow_actions=True)
    except (ContainerNotFoundError, ContainerActionError, DockerNotAvailableError) as exc:
        audit.record("action", target=args.name, result="error", detail={"action": args.action})
        _error(str(exc))
        return 1
    audit.record("action", target=args.name, detail={"action": args.action, "state": info.state})
    Console().print(f"[green]{args.action} OK[/green] · {info.name} está en estado {info.state}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    audit = AuditLog(getattr(args, "audit_log", None))
    try:
        if args.command == "logs":
            return _cmd_logs(args, audit)
        if args.command == "stats":
            return _cmd_stats(args, audit)
        if args.command == "action":
            return _cmd_action(args, audit)
        return _cmd_list(args, audit)
    except (
        DockerNotAvailableError,
        ContainerNotFoundError,
        ReadOnlyModeError,
        ContainerActionError,
        ValueError,
    ) as exc:
        _error(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
