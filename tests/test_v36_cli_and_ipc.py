"""Testes v3.6.0 (Feature 6.2): parse_cli_args, guarda UNC e Named Pipe IPC estendido."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from macker.main import _is_unc_path_str, parse_cli_args
from macker.native.win32_ipc import (
    MAX_IPC_PAYLOAD_BYTES,
    SingleInstanceIpcServer,
    send_ipc_command,
    send_ipc_request,
)


def test_parse_cli_args_all_v36_flags_and_equals_forms(tmp_path: Path) -> None:
    macro_file = tmp_path / "run.macker"
    macro_file.write_text('{"keyboard_actions": []}', encoding="utf-8")

    parsed_space = parse_cli_args(
        [
            "--minimized",
            "--headless",
            "--stop",
            "--play",
            str(macro_file),
            "--profile",
            "game_1",
            "--clicker",
            "TOGGLE",
        ]
    )
    assert parsed_space.minimized is True
    assert parsed_space.headless is True
    assert parsed_space.stop_all is True
    assert parsed_space.play_macro == macro_file
    assert parsed_space.profile_id == "game_1"
    assert parsed_space.clicker_command == "toggle"
    assert parsed_space.macro_file is None

    parsed_eq = parse_cli_args(
        [
            f"--play={macro_file}",
            "--profile=boss_farm",
            "--clicker=start",
        ]
    )
    assert parsed_eq.play_macro == macro_file
    assert parsed_eq.profile_id == "boss_farm"
    assert parsed_eq.clicker_command == "start"

    parsed_stop = parse_cli_args(["--clicker=stop"])
    assert parsed_stop.clicker_command == "stop"

    parsed_bad_clicker = parse_cli_args(["--clicker", "invalid_cmd"])
    assert parsed_bad_clicker.clicker_command is None


def test_parse_cli_args_missing_value_guard_and_platform_restarting() -> None:
    # Nunca deve engolir a próxima --flag como valor de --play / --profile / --clicker
    parsed = parse_cli_args(
        ["--play", "--profile", "--clicker", "--stop", "--minimized"]
    )
    assert parsed.play_macro is None
    assert parsed.profile_id is None
    assert parsed.clicker_command is None
    assert parsed.stop_all is True
    assert parsed.minimized is True

    # -platform seguido de --restarting não pode engolir --restarting
    parsed_qt = parse_cli_args(["-platform", "--restarting", "--headless"])
    assert parsed_qt.restarting is True
    assert parsed_qt.headless is True

    # -platform offscreen deve consumir "offscreen" normalmente
    parsed_qt_val = parse_cli_args(["-platform", "offscreen", "--minimized"])
    assert parsed_qt_val.minimized is True
    assert parsed_qt_val.restarting is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (r"\\server\share\macro.macker", True),
        ("//server/share/macro.macker", True),
        (r"\\?\UNC\server\share\macro.macker", True),
        (r"\\?\unc\server\share\macro.macker", True),
        (r"C:\Users\brn\macros\farm.macker", False),
        ("macros/farm.macker.json", False),
        ("", False),
    ],
)
def test_is_unc_path_str_covers_all_forms(raw: str, expected: bool) -> None:
    assert _is_unc_path_str(raw) is expected


def test_named_pipe_roundtrip_new_requests_and_legacy_commands() -> None:
    pipe_name = rf"\\.\pipe\MackerTestV36Ipc_{uuid4().hex}"
    requests_seen: list[dict[str, Any]] = []
    legacy_seen: list[tuple[str, str | None]] = []
    got_legacy = threading.Event()

    def _on_message(action: str, path: str | None) -> None:
        legacy_seen.append((action, path))
        if len(legacy_seen) >= 2:
            got_legacy.set()

    def _on_request(payload: dict[str, Any]) -> dict[str, Any]:
        requests_seen.append(dict(payload))
        action = payload["action"]
        if action == "status":
            return {
                "ok": True,
                "version": "3.6.0",
                "active_profile_id": "default",
                "player_state": "idle",
                "clicker_state": "idle",
                "anti_afk_running": False,
                "recorder_active": False,
                "current_macro_name": "TestMacro",
                "sleep_timer_remaining_s": None,
            }
        return {"ok": True, "echo_action": action}

    server = SingleInstanceIpcServer(
        on_message=_on_message,
        on_request=_on_request,
        pipe_name=pipe_name,
    )
    try:
        assert server.start() is True

        # Novas requisições JSON
        status_resp = send_ipc_request(
            {"action": "status"}, pipe_name=pipe_name, timeout_ms=1000
        )
        assert status_resp is not None
        assert status_resp["ok"] is True
        assert status_resp["current_macro_name"] == "TestMacro"

        stop_resp = send_ipc_request(
            {"action": "stop_all"}, pipe_name=pipe_name, timeout_ms=1000
        )
        assert stop_resp == {"ok": True, "echo_action": "stop_all"}

        prof_resp = send_ipc_request(
            {"action": "switch_profile", "profile_id": "game_fps"},
            pipe_name=pipe_name,
            timeout_ms=1000,
        )
        assert prof_resp == {"ok": True, "echo_action": "switch_profile"}

        click_resp = send_ipc_request(
            {"action": "clicker_control", "command": "toggle"},
            pipe_name=pipe_name,
            timeout_ms=1000,
        )
        assert click_resp == {"ok": True, "echo_action": "clicker_control"}

        play_resp = send_ipc_request(
            {
                "action": "play_macro",
                "path": r"C:\macros\combo.macker.json",
                "repeat": 2,
                "speed": 1.5,
            },
            pipe_name=pipe_name,
            timeout_ms=1000,
        )
        assert play_resp == {"ok": True, "echo_action": "play_macro"}

        # Comandos legados continuam respondendo OK\n
        assert send_ipc_command("activate", pipe_name=pipe_name, timeout_ms=1000) is True
        assert (
            send_ipc_command(
                "open_file",
                r"C:\macros\legacy.macker",
                pipe_name=pipe_name,
                timeout_ms=1000,
            )
            is True
        )
        assert got_legacy.wait(timeout=1.0) is True
        assert legacy_seen == [
            ("activate", None),
            ("open_file", r"C:\macros\legacy.macker"),
        ]
        assert [req["action"] for req in requests_seen] == [
            "status",
            "stop_all",
            "switch_profile",
            "clicker_control",
            "play_macro",
        ]
    finally:
        t_stop = time.perf_counter()
        server.stop()
        assert (time.perf_counter() - t_stop) < 0.5


def test_named_pipe_rejects_invalid_and_oversized_payloads() -> None:
    pipe_name = rf"\\.\pipe\MackerTestV36Reject_{uuid4().hex}"
    handled: list[dict[str, Any]] = []

    server = SingleInstanceIpcServer(
        on_request=lambda payload: (handled.append(payload) or {"ok": True}),
        pipe_name=pipe_name,
    )
    try:
        assert server.start() is True

        # Oversized (> MAX_IPC_PAYLOAD_BYTES) rejeitado no cliente
        oversized = "X" * (MAX_IPC_PAYLOAD_BYTES + 64)
        assert (
            send_ipc_request(
                {"action": "play_macro", "path": oversized + ".macker"},
                pipe_name=pipe_name,
                timeout_ms=500,
            )
            is None
        )

        # Ação desconhecida
        resp_unknown = send_ipc_request(
            {"action": "evil_action"}, pipe_name=pipe_name, timeout_ms=500
        )
        assert resp_unknown is not None
        assert resp_unknown["ok"] is False
        assert resp_unknown["error"] == "invalid_action"

        # Caminhos UNC bloqueados
        for unc in (
            r"\\server\share\a.macker",
            "//server/share/a.macker",
            r"\\?\UNC\server\share\a.macker",
        ):
            resp_unc = send_ipc_request(
                {"action": "play_macro", "path": unc},
                pipe_name=pipe_name,
                timeout_ms=500,
            )
            assert resp_unc is not None
            assert resp_unc["ok"] is False
            assert resp_unc["error"] == "unc_path_rejected"

        # Extensão inválida
        resp_ext = send_ipc_request(
            {"action": "play_macro", "path": r"C:\macros\malware.exe"},
            pipe_name=pipe_name,
            timeout_ms=500,
        )
        assert resp_ext is not None
        assert resp_ext["ok"] is False
        assert resp_ext["error"] == "invalid_extension"

        # clicker_control inválido
        resp_cmd = send_ipc_request(
            {"action": "clicker_control", "command": "explode"},
            pipe_name=pipe_name,
            timeout_ms=500,
        )
        assert resp_cmd is not None
        assert resp_cmd["ok"] is False
        assert resp_cmd["error"] == "invalid_command"

        # profile_id vazio
        resp_prof = send_ipc_request(
            {"action": "switch_profile", "profile_id": "   "},
            pipe_name=pipe_name,
            timeout_ms=500,
        )
        assert resp_prof is not None
        assert resp_prof["ok"] is False
        assert resp_prof["error"] == "invalid_profile_id"

        # Nenhum payload inválido chegou ao handler
        assert handled == []
    finally:
        t_stop = time.perf_counter()
        server.stop()
        assert (time.perf_counter() - t_stop) < 0.5
