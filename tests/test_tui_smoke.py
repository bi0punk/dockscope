from __future__ import annotations

import asyncio
from unittest.mock import patch

from textual.widgets import DataTable

from dockscope.models import ContainerInfo, PortMapping
from dockscope.tui import DockscopeApp


def test_tui_mounts_and_lists_containers() -> None:
    container = ContainerInfo(
        name="web",
        state="running",
        image="nginx:latest",
        ports=[PortMapping(container_port="80/tcp", host_ip="0.0.0.0", host_port="8080")],
        container_id="abcdef1234567890",
        health="healthy",
    )

    async def run() -> None:
        app = DockscopeApp(refresh_seconds=0.5)
        with patch("dockscope.tui.list_containers", return_value=[container]):
            async with app.run_test() as pilot:
                await pilot.pause()
                table = app.query_one(DataTable)
                assert table.row_count == 1
                assert app._selected_name == "web"

    asyncio.run(run())
