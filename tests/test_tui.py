from __future__ import annotations

from dockscope.tui import ConfirmScreen, DockscopeApp


def test_app_defaults() -> None:
    app = DockscopeApp()
    assert app.allow_actions is False
    assert app.show_all is True
    assert app.refresh_seconds >= 0.5
    assert app.log_tail == 200


def test_app_options_are_clamped() -> None:
    app = DockscopeApp(
        allow_actions=True,
        show_all=False,
        refresh_seconds=0.01,
        log_tail=0,
        initial_filter="web",
    )
    assert app.allow_actions is True
    assert app.show_all is False
    assert app.refresh_seconds == 0.5
    assert app.log_tail == 1
    assert app._filter == "web"


def test_confirm_screen_message() -> None:
    screen = ConfirmScreen("¿reiniciar web?")
    assert screen.message == "¿reiniciar web?"
