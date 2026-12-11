from __future__ import annotations

import os
import sys
from argparse import ArgumentParser
from asyncio import to_thread
from pathlib import Path
from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
)

from . import __version__
from .audit import AuditLog
from .docker_ops import (
    ContainerActionError,
    ContainerNotFoundError,
    DockerNotAvailableError,
    container_action,
    get_container_logs,
    get_container_stats,
    list_containers,
)
from .formatting import human_bytes, human_percent
from .models import ContainerInfo


class ConfirmScreen(ModalScreen[bool]):
    """Small confirmation dialog for destructive actions."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "dismiss(False)", "Cancelar"),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Label(self.message, id="confirm-message")
            with Horizontal(id="confirm-buttons"):
                yield Button("Cancelar", id="cancel")
                yield Button("Confirmar", id="confirm", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")


class DockscopeApp(App[None]):
    TITLE = "DockScope"
    CSS = """
    Screen { background: $surface; }
    #toolbar { height: 3; padding: 0 1; }
    #filter { width: 1fr; }
    #mode { width: 22; content-align: center middle; text-style: bold; }
    #main { height: 1fr; }
    #containers { width: 55%; height: 1fr; }
    #side { width: 45%; height: 1fr; border-left: solid $primary; }
    #details { height: auto; min-height: 7; padding: 1 2; }
    TabbedContent { height: 1fr; }
    #logs { height: 1fr; }
    #metrics { height: 1fr; padding: 1 2; }
    ConfirmScreen { align: center middle; }
    #confirm-dialog {
        width: 64;
        height: auto;
        padding: 1 2;
        border: thick $error;
        background: $surface;
    }
    #confirm-buttons { height: 3; align-horizontal: right; }
    #confirm-buttons Button { margin-left: 1; }
    """

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("r", "refresh", "Refrescar"),
        Binding("l", "load_logs", "Logs"),
        Binding("m", "load_stats", "Métricas"),
        Binding("s", "start_container", "Start"),
        Binding("x", "stop_container", "Stop"),
        Binding("ctrl+r", "restart_container", "Restart"),
        Binding("q", "quit", "Salir"),
    ]

    def __init__(
        self,
        *,
        allow_actions: bool = False,
        show_all: bool = True,
        refresh_seconds: float = 2.0,
        log_tail: int = 200,
        audit_path: Path | str | None = None,
        initial_filter: str = "",
    ) -> None:
        super().__init__()
        self.allow_actions = allow_actions
        self.show_all = show_all
        self.refresh_seconds = max(0.5, refresh_seconds)
        self.log_tail = max(1, log_tail)
        self.audit = AuditLog(audit_path)
        self._containers: list[ContainerInfo] = []
        self._selected_name: str | None = None
        self._filter = initial_filter

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="toolbar"):
            yield Input(
                value=self._filter,
                placeholder="Filtrar por nombre, imagen, estado o compose...",
                id="filter",
            )
            yield Static(
                "ACTIONS ENABLED" if self.allow_actions else "READ-ONLY",
                id="mode",
                markup=False,
            )
        with Horizontal(id="main"):
            yield DataTable(id="containers", cursor_type="row", zebra_stripes=True)
            with Vertical(id="side"):
                yield Static("Selecciona un contenedor", id="details", markup=False)
                with TabbedContent(initial="logs-tab"):
                    with TabPane("Logs", id="logs-tab"):
                        yield RichLog(id="logs", wrap=True, markup=False, highlight=False)
                    with TabPane("Métricas", id="metrics-tab"):
                        yield Static("-", id="metrics", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Name", "State", "Health", "Image", "Compose", "Ports")
        if self._filter:
            self.query_one("#filter", Input).value = self._filter
        self.refresh_containers(silent=True)
        self.set_interval(self.refresh_seconds, self._auto_refresh)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter":
            self._filter = event.value
            self._render_table()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._select_from_event(event)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._select_from_event(event)
        self._refresh_active_panel(silent=False)

    def _select_from_event(self, event) -> None:
        value = event.row_key.value if event.row_key else None
        if value:
            self._selected_name = str(value)
            self._update_details()

    def _filtered(self) -> list[ContainerInfo]:
        if not self._filter:
            return list(self._containers)
        return [container for container in self._containers if container.matches(self._filter)]

    def _selected(self) -> ContainerInfo | None:
        if not self._selected_name:
            return None
        return next(
            (container for container in self._containers if container.name == self._selected_name),
            None,
        )

    def _render_table(self) -> None:
        table = self.query_one(DataTable)
        table.clear()
        containers = self._filtered()
        for container in containers:
            table.add_row(
                container.name,
                container.state,
                container.health_label,
                container.image,
                container.compose_label,
                container.format_ports(),
                key=container.name,
            )
        names = [container.name for container in containers]
        if not names:
            self._selected_name = None
            self._update_details()
            return
        if self._selected_name not in names:
            self._selected_name = names[0]
        try:
            table.move_cursor(row=names.index(self._selected_name), animate=False)
        except (ValueError, IndexError):
            pass
        self._update_details()

    def _update_details(self) -> None:
        details = self.query_one("#details", Static)
        container = self._selected()
        if container is None:
            details.update("Selecciona un contenedor")
            return
        details.update(
            "\n".join(
                [
                    f"Name:     {container.name}",
                    f"ID:       {container.short_id}",
                    f"State:    {container.state}",
                    f"Health:   {container.health_label}",
                    f"Image:    {container.image}",
                    f"Compose:  {container.compose_label}",
                    f"Ports:    {container.format_ports()}",
                    f"Created:  {container.created or '-'}",
                ]
            )
        )

    def refresh_containers(self, *, silent: bool = False) -> None:
        self.run_worker(
            self._load_containers(silent),
            exclusive=True,
            group="containers",
            exit_on_error=False,
        )

    async def _load_containers(self, silent: bool) -> None:
        try:
            containers = await to_thread(list_containers, self.show_all)
        except DockerNotAvailableError as exc:
            self._containers = []
            self._render_table()
            if not silent:
                self.notify(str(exc), severity="error", timeout=10)
            return
        self._containers = containers
        self._render_table()

    def _refresh_active_panel(self, *, silent: bool = True) -> None:
        tabs = self.query_one(TabbedContent)
        if tabs.active == "logs-tab":
            self._load_logs(silent=silent)
        elif tabs.active == "metrics-tab":
            self._load_stats(silent=silent)

    def _auto_refresh(self) -> None:
        self.refresh_containers(silent=True)
        self._refresh_active_panel(silent=True)

    def _load_logs(self, *, silent: bool = False) -> None:
        name = self._selected_name
        if not name:
            return
        self.run_worker(
            self._fetch_logs(name, silent),
            exclusive=True,
            group="logs",
            exit_on_error=False,
        )

    async def _fetch_logs(self, name: str, silent: bool) -> None:
        try:
            text = await to_thread(get_container_logs, name, self.log_tail)
        except (DockerNotAvailableError, ContainerNotFoundError) as exc:
            if not silent:
                self.notify(str(exc), severity="error", timeout=10)
            return
        log = self.query_one("#logs", RichLog)
        log.clear()
        log.write(text or "(sin logs)")
        if not silent:
            self.audit.record("logs", target=name, detail={"tail": self.log_tail})

    def _load_stats(self, *, silent: bool = False) -> None:
        name = self._selected_name
        if not name:
            return
        self.run_worker(
            self._fetch_stats(name, silent),
            exclusive=True,
            group="stats",
            exit_on_error=False,
        )

    async def _fetch_stats(self, name: str, silent: bool) -> None:
        try:
            stats = await to_thread(get_container_stats, name)
        except (DockerNotAvailableError, ContainerNotFoundError) as exc:
            if not silent:
                self.notify(str(exc), severity="error", timeout=10)
            return
        self.query_one("#metrics", Static).update(
            "\n".join(
                [
                    f"CPU:        {human_percent(stats.cpu_percent)}",
                    f"Memory:     {human_bytes(stats.memory_usage)} / "
                    f"{human_bytes(stats.memory_limit)} ({human_percent(stats.memory_percent)})",
                    f"Network:    RX {human_bytes(stats.network_rx)} · "
                    f"TX {human_bytes(stats.network_tx)}",
                    f"Block I/O:  R {human_bytes(stats.block_read)} · "
                    f"W {human_bytes(stats.block_write)}",
                    f"PIDs:       {stats.pids}",
                ]
            )
        )
        if not silent:
            self.audit.record("stats", target=name)

    def _confirm_action(self, action: str) -> None:
        if not self.allow_actions:
            self.notify(
                "Modo solo lectura. Inicia la TUI con --allow-actions para mutar contenedores.",
                severity="warning",
                timeout=8,
            )
            return
        name = self._selected_name
        if not name:
            self.notify("Selecciona un contenedor primero.", severity="warning")
            return
        self.push_screen(
            ConfirmScreen(f"¿{action} el contenedor '{name}'?"),
            lambda confirmed: self._run_action(name, action) if confirmed else None,
        )

    def _run_action(self, name: str, action: str) -> None:
        self.run_worker(
            self._do_action(name, action),
            exclusive=False,
            group="actions",
            exit_on_error=False,
        )

    async def _do_action(self, name: str, action: str) -> None:
        try:
            info = await to_thread(
                container_action,
                name,
                action,
                allow_actions=True,
            )
        except (DockerNotAvailableError, ContainerNotFoundError, ContainerActionError) as exc:
            self.audit.record("action", target=name, result="error", detail={"action": action})
            self.notify(str(exc), severity="error", timeout=10)
            return
        self.audit.record("action", target=name, detail={"action": action, "state": info.state})
        self.notify(f"{action} OK · {name} está en estado {info.state}", timeout=5)
        self.refresh_containers(silent=True)

    def action_refresh(self) -> None:
        self.refresh_containers()

    def action_load_logs(self) -> None:
        self._load_logs(silent=False)

    def action_load_stats(self) -> None:
        self._load_stats(silent=False)

    def action_start_container(self) -> None:
        self._confirm_action("start")

    def action_stop_container(self) -> None:
        self._confirm_action("stop")

    def action_restart_container(self) -> None:
        self._confirm_action("restart")

    def action_quit(self) -> None:
        self.exit()


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog="dockscope-tui",
        description="DockScope TUI · read-only by default",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--allow-actions",
        action="store_true",
        help="Habilitar start/stop/restart con confirmación",
    )
    parser.add_argument(
        "--running",
        action="store_true",
        help="Mostrar solo contenedores en ejecución",
    )
    parser.add_argument(
        "--refresh",
        type=float,
        default=float(os.environ.get("DOCKSCOPE_REFRESH_SECONDS", "2")),
        help="Intervalo de refresco en segundos (default: 2)",
    )
    parser.add_argument(
        "--tail",
        type=int,
        default=int(os.environ.get("DOCKSCOPE_LOG_TAIL", "200")),
        help="Líneas de log a mostrar (default: 200)",
    )
    parser.add_argument("--filter", default="", help="Filtro inicial")
    parser.add_argument("--audit-log", type=Path, default=None, help="Ruta del JSONL de auditoría")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    app = DockscopeApp(
        allow_actions=args.allow_actions,
        show_all=not args.running,
        refresh_seconds=args.refresh,
        log_tail=args.tail,
        audit_path=args.audit_log,
        initial_filter=args.filter,
    )
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
