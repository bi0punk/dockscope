from __future__ import annotations

import json
from unittest.mock import patch

from dockscope.cli import main, parse_args, run_json
from dockscope.docker_ops import ContainerNotFoundError
from dockscope.models import ContainerInfo, ContainerStats, PortMapping


def sample_container() -> ContainerInfo:
    return ContainerInfo(
        name="web",
        state="running",
        image="nginx:latest",
        ports=[PortMapping(container_port="80/tcp", host_ip="0.0.0.0", host_port="8080")],
        container_id="abcdef1234567890",
        health="healthy",
        compose_project="lab",
        compose_service="web",
        created="2026-12-11T00:00:00Z",
    )


def test_parse_args_defaults() -> None:
    args = parse_args([])
    assert args.command is None
    assert args.json is False
    assert args.running is False
    assert args.filter == ""


def test_parse_args_subcommands() -> None:
    logs = parse_args(["logs", "web", "--tail", "5"])
    assert logs.command == "logs"
    assert logs.name == "web"
    assert logs.tail == 5
    stats = parse_args(["stats", "web", "--json"])
    assert stats.stats_json is True
    action = parse_args(["action", "web", "start", "--allow-actions"])
    assert action.action == "start"
    assert action.allow_actions is True


def test_run_json() -> None:
    data = json.loads(run_json([sample_container()]))
    assert data[0]["name"] == "web"
    assert data[0]["short_id"] == "abcdef123456"
    assert data[0]["compose"] == {"project": "lab", "service": "web"}
    assert data[0]["ports"][0]["host_port"] == "8080"


@patch("dockscope.cli.list_containers")
def test_main_list_table(mock_list, capsys, tmp_path) -> None:
    mock_list.return_value = [sample_container()]
    code = main(["--audit-log", str(tmp_path / "audit.jsonl")])
    assert code == 0
    out = capsys.readouterr().out
    assert "web" in out
    assert "nginx:latest" in out


@patch("dockscope.cli.list_containers")
def test_main_list_json(mock_list, capsys, tmp_path) -> None:
    mock_list.return_value = [sample_container()]
    code = main(["--json", "--audit-log", str(tmp_path / "audit.jsonl")])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["name"] == "web"


@patch("dockscope.cli.list_containers")
def test_main_list_filters(mock_list, capsys, tmp_path) -> None:
    mock_list.return_value = []
    code = main(
        [
            "--running",
            "--filter",
            "nginx",
            "--state",
            "running",
            "--image",
            "nginx",
            "--compose",
            "lab",
            "--audit-log",
            str(tmp_path / "audit.jsonl"),
        ]
    )
    assert code == 0
    mock_list.assert_called_once_with(
        show_all=False,
        query="nginx",
        state="running",
        image="nginx",
        compose_project="lab",
    )


@patch("dockscope.cli.get_container_logs", return_value="line one\n")
def test_main_logs(mock_logs, capsys, tmp_path) -> None:
    code = main(
        ["--audit-log", str(tmp_path / "audit.jsonl"), "logs", "web", "--tail", "10"]
    )
    assert code == 0
    assert "line one" in capsys.readouterr().out
    mock_logs.assert_called_once_with("web", tail=10)


@patch("dockscope.cli.stream_container_logs", return_value=iter(["live\n"]))
def test_main_logs_follow(mock_stream, capsys, tmp_path) -> None:
    code = main(
        ["--audit-log", str(tmp_path / "audit.jsonl"), "logs", "web", "--follow"]
    )
    assert code == 0
    assert "live" in capsys.readouterr().out


@patch("dockscope.cli.get_container_stats")
def test_main_stats_json(mock_stats, capsys, tmp_path) -> None:
    mock_stats.return_value = ContainerStats(
        cpu_percent=12.5,
        memory_usage=1024,
        memory_limit=2048,
        memory_percent=50.0,
        network_rx=10,
        network_tx=20,
        block_read=30,
        block_write=40,
        pids=2,
    )
    code = main(
        ["--audit-log", str(tmp_path / "audit.jsonl"), "stats", "web", "--json"]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["cpu_percent"] == 12.5
    assert data["pids"] == 2


def test_main_action_read_only(capsys, tmp_path) -> None:
    code = main(
        ["--audit-log", str(tmp_path / "audit.jsonl"), "action", "web", "restart"]
    )
    assert code == 1
    assert "solo lectura" in capsys.readouterr().err


@patch("dockscope.cli.container_action")
def test_main_action_allowed(mock_action, capsys, tmp_path) -> None:
    mock_action.return_value = sample_container()
    audit = tmp_path / "audit.jsonl"
    code = main(
        [
            "--audit-log",
            str(audit),
            "action",
            "web",
            "restart",
            "--allow-actions",
            "--yes",
        ]
    )
    assert code == 0
    assert "restart OK" in capsys.readouterr().out
    assert "restart" in audit.read_text(encoding="utf-8")


@patch("dockscope.cli.container_action", side_effect=ContainerNotFoundError("missing"))
def test_main_action_failure_is_audited(mock_action, capsys, tmp_path) -> None:
    audit = tmp_path / "audit.jsonl"
    code = main(
        [
            "--audit-log",
            str(audit),
            "action",
            "ghost",
            "start",
            "--allow-actions",
            "--yes",
        ]
    )
    assert code == 1
    record = json.loads(audit.read_text(encoding="utf-8").splitlines()[0])
    assert record["result"] == "error"
