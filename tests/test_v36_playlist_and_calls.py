"""Testes v3.6.0 (Feature 2.3): CallMacroAction, MacroPlaylist, ciclos e playlist player."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from macker.core.playlist_player import (
    MAX_CALL_DEPTH,
    MacroPlaylistPlayer,
    detect_macro_cycles,
    resolve_call_macro_path,
)
from macker.core.storage import (
    MAX_MACRO_FILE_BYTES,
    load_playlist,
    save_playlist,
)
from macker.models import (
    CallMacroAction,
    KeyboardAction,
    MacroDocument,
    MacroPlaylist,
    PlaylistStep,
)


def _kb_doc(name: str, vk: int = 0x41) -> MacroDocument:
    return MacroDocument(
        name=name,
        keyboard_actions=[
            KeyboardAction(
                vk_code=vk,
                scan_code=0x1E,
                key_name=name,
                start_ms=0,
                duration_ms=20,
            )
        ],
    )


class _FakePlayerService:
    def __init__(self, *, fail_names: set[str] | None = None, on_call=None) -> None:
        self.fail_names = fail_names or set()
        self.on_call = on_call
        self.calls: list[tuple[str, int, float]] = []
        self.stop_called = 0

    def play_blocking(
        self,
        document: MacroDocument,
        *,
        repeat: int | None = None,
        speed: float | None = None,
        target_window=None,
    ) -> None:
        self.calls.append((document.name, int(repeat or 0), float(speed or 0.0)))
        if self.on_call is not None:
            self.on_call(document, len(self.calls))
        if document.name in self.fail_names:
            raise RuntimeError(f"boom:{document.name}")

    def stop(self, *, wait: bool = False) -> None:
        self.stop_called += 1


def test_call_macro_and_playlist_serialization_and_unc_rejection() -> None:
    call = CallMacroAction(
        macro_path="sub/combo.macker.json",
        timestamp_ms=250,
        repeat=3,
        speed=1.5,
    )
    assert CallMacroAction.from_dict(call.to_dict()) == call

    step = PlaylistStep(
        macro_path="combo.macker",
        repeat=2,
        delay_after_ms=100,
        speed=2.0,
        enabled=True,
    )
    playlist = MacroPlaylist(
        name="Farm",
        steps=[step, PlaylistStep(macro_path="idle.json", enabled=False)],
        loop=True,
        stop_on_error=False,
    )
    restored = MacroPlaylist.from_dict(playlist.to_dict())
    assert restored.name == "Farm"
    assert restored.loop is True
    assert restored.stop_on_error is False
    assert len(restored.steps) == 2
    assert restored.steps[0].macro_path == "combo.macker"
    assert restored.steps[1].enabled is False

    # Rejeição de caminhos UNC e vazios
    for bad_path in (
        "",
        "   ",
        r"\\server\share\macro.macker.json",
        "//server/share/macro.macker.json",
        r"\\?\UNC\server\share\macro.json",
    ):
        with pytest.raises(ValueError):
            CallMacroAction(macro_path=bad_path, timestamp_ms=0)
        with pytest.raises(ValueError):
            PlaylistStep(macro_path=bad_path)


def test_save_and_load_playlist_roundtrip_bom_and_size_limit(tmp_path: Path) -> None:
    target = tmp_path / "farm.mackerlist.json"
    playlist = MacroPlaylist(
        name="Diária",
        steps=[PlaylistStep(macro_path="a.macker.json", repeat=2, delay_after_ms=50)],
        loop=False,
        stop_on_error=True,
    )
    save_playlist(playlist, target)
    loaded = load_playlist(target)
    assert loaded.name == "Diária"
    assert len(loaded.steps) == 1
    assert loaded.steps[0].repeat == 2

    # Suporta UTF-8 BOM
    bom_path = tmp_path / "bom.mackerlist.json"
    bom_path.write_text(target.read_text(encoding="utf-8"), encoding="utf-8-sig")
    assert load_playlist(bom_path).name == "Diária"

    # Rejeita JSON sem 'steps'
    bad_path = tmp_path / "bad.mackerlist.json"
    bad_path.write_text('{"name": "sem steps"}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_playlist(bad_path)

    # Rejeita arquivo > MAX_MACRO_FILE_BYTES (sem alocar 16 MB em disco via mock de stat)
    oversized = tmp_path / "huge.mackerlist.json"
    oversized.write_text('{"steps": []}', encoding="utf-8")
    real_stat = Path.stat

    class _FakeStat:
        def __init__(self, st_size: int) -> None:
            self.st_size = st_size

    def _fake_stat(self: Path, *args, **kwargs):
        if self == oversized:
            return _FakeStat(MAX_MACRO_FILE_BYTES + 1)
        return real_stat(self, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Path, "stat", _fake_stat)
        with pytest.raises(ValueError, match="16 MB"):
            load_playlist(oversized)


def test_resolve_call_macro_path_blocks_unc_and_invalid_suffix(tmp_path: Path) -> None:
    base_dir = tmp_path / "base"
    macros_dir = tmp_path / "macros"
    base_dir.mkdir()
    macros_dir.mkdir()

    file_in_base = base_dir / "step.macker.json"
    file_in_base.write_text("{}", encoding="utf-8")
    file_in_macros = macros_dir / "shared.macker"
    file_in_macros.write_text("{}", encoding="utf-8")

    assert (
        resolve_call_macro_path("step.macker.json", base_dir=base_dir, macros_dir=macros_dir)
        == file_in_base.resolve()
    )
    assert (
        resolve_call_macro_path("shared.macker", base_dir=base_dir, macros_dir=macros_dir)
        == file_in_macros.resolve()
    )
    assert (
        resolve_call_macro_path(str(file_in_macros), base_dir=base_dir, macros_dir=macros_dir)
        == file_in_macros.resolve()
    )

    for bad in (
        "",
        r"\\server\share\a.macker.json",
        "//server/share/a.json",
        r"\\?\unc\host\share\a.macker",
        "script.exe",
        "notes.txt",
        "macro.yaml",
    ):
        with pytest.raises(ValueError):
            resolve_call_macro_path(bad, base_dir=base_dir, macros_dir=macros_dir)


def test_detect_macro_cycles_direct_indirect_diamond_and_max_depth(tmp_path: Path) -> None:
    a = tmp_path / "a.macker.json"
    b = tmp_path / "b.macker.json"
    c = tmp_path / "c.macker.json"
    d = tmp_path / "d.macker.json"

    # Ciclo direto: A -> A
    direct_map = {
        a.resolve(): MacroDocument(
            call_macro_actions=[CallMacroAction(macro_path="a.macker.json", timestamp_ms=0)]
        )
    }
    cycles_direct = detect_macro_cycles(a, loader=lambda p: direct_map[p.resolve()])
    assert len(cycles_direct) == 1
    assert cycles_direct[0][0] == cycles_direct[0][-1] == str(a.resolve())

    # Ciclo indireto: A -> B -> C -> A
    indirect_map = {
        a.resolve(): MacroDocument(
            call_macro_actions=[CallMacroAction(macro_path="b.macker.json", timestamp_ms=0)]
        ),
        b.resolve(): MacroDocument(
            call_macro_actions=[CallMacroAction(macro_path="c.macker.json", timestamp_ms=0)]
        ),
        c.resolve(): MacroDocument(
            call_macro_actions=[CallMacroAction(macro_path="a.macker.json", timestamp_ms=0)]
        ),
    }
    cycles_indirect = detect_macro_cycles(a, loader=lambda p: indirect_map[p.resolve()])
    assert len(cycles_indirect) == 1
    assert len(cycles_indirect[0]) == 4
    assert cycles_indirect[0][0] == str(a.resolve())
    assert cycles_indirect[0][-1] == str(a.resolve())

    # Diamante acíclico: A -> B, A -> C, B -> D, C -> D (OK)
    diamond_map = {
        a.resolve(): MacroDocument(
            call_macro_actions=[
                CallMacroAction(macro_path="b.macker.json", timestamp_ms=0),
                CallMacroAction(macro_path="c.macker.json", timestamp_ms=10),
            ]
        ),
        b.resolve(): MacroDocument(
            call_macro_actions=[CallMacroAction(macro_path="d.macker.json", timestamp_ms=0)]
        ),
        c.resolve(): MacroDocument(
            call_macro_actions=[CallMacroAction(macro_path="d.macker.json", timestamp_ms=0)]
        ),
        d.resolve(): _kb_doc("D"),
    }
    assert detect_macro_cycles(a, loader=lambda p: diamond_map[p.resolve()]) == []

    # Respeita MAX_CALL_DEPTH sem estourar recursão
    chain_len = MAX_CALL_DEPTH + 4
    chain_paths = [tmp_path / f"n{i}.macker.json" for i in range(chain_len)]
    chain_map: dict[Path, MacroDocument] = {}
    for i, path in enumerate(chain_paths):
        next_calls = (
            [CallMacroAction(macro_path=chain_paths[i + 1].name, timestamp_ms=0)]
            if i + 1 < chain_len
            else [CallMacroAction(macro_path=chain_paths[0].name, timestamp_ms=0)]
        )
        chain_map[path.resolve()] = MacroDocument(call_macro_actions=next_calls)

    # Com teto MAX_CALL_DEPTH, a aresta de volta após depth >= MAX_CALL_DEPTH é podada
    assert (
        detect_macro_cycles(
            chain_paths[0],
            loader=lambda p: chain_map[p.resolve()],
            max_depth=MAX_CALL_DEPTH,
        )
        == []
    )
    # Com profundidade suficiente, detecta o ciclo
    assert (
        len(
            detect_macro_cycles(
                chain_paths[0],
                loader=lambda p: chain_map[p.resolve()],
                max_depth=chain_len + 1,
            )
        )
        == 1
    )


def test_playlist_player_sequential_skip_repeat_delay_and_stop_on_error(
    tmp_path: Path,
) -> None:
    docs = {
        (tmp_path / "one.macker.json").resolve(): _kb_doc("One"),
        (tmp_path / "skip.macker.json").resolve(): _kb_doc("Skip"),
        (tmp_path / "bad.macker.json").resolve(): _kb_doc("Bad"),
        (tmp_path / "two.macker.json").resolve(): _kb_doc("Two"),
    }
    step_events: list[tuple[int, str, str]] = []
    state_events: list[str] = []
    wait_calls: list[float] = []

    def fake_wait(target: float, ev: threading.Event | None) -> bool:
        wait_calls.append(target)
        return ev is None or not ev.is_set()

    playlist = MacroPlaylist(
        name="Seq",
        steps=[
            PlaylistStep(macro_path="one.macker.json", repeat=2, delay_after_ms=150, speed=1.5),
            PlaylistStep(macro_path="skip.macker.json", enabled=False),
            PlaylistStep(macro_path="bad.macker.json", repeat=1),
            PlaylistStep(macro_path="two.macker.json", repeat=3, speed=0.8),
        ],
        loop=False,
        stop_on_error=True,
    )

    fake_stop_true = _FakePlayerService(fail_names={"Bad"})
    runner_true = MacroPlaylistPlayer(
        fake_stop_true,  # type: ignore[arg-type]
        loader=lambda p: docs[p.resolve()],
        macros_dir=tmp_path,
        wait_fn=fake_wait,
        on_step_changed=lambda i, s, e: step_events.append((i, s, e)),
        on_state_changed=state_events.append,
    )
    completed = runner_true.play_blocking(playlist, base_dir=tmp_path)
    assert completed == 1
    assert fake_stop_true.calls == [("One", 2, 1.5), ("Bad", 1, 1.0)]
    assert len(wait_calls) == 1
    assert (1, "skipped", "") in step_events
    assert any(i == 2 and s == "error" for i, s, _ in step_events)
    assert state_events == ["running", "idle"]

    # Com stop_on_error=False continua para Two
    playlist_cont = MacroPlaylist.from_dict(playlist.to_dict())
    playlist_cont.stop_on_error = False
    fake_stop_false = _FakePlayerService(fail_names={"Bad"})
    runner_false = MacroPlaylistPlayer(
        fake_stop_false,  # type: ignore[arg-type]
        loader=lambda p: docs[p.resolve()],
        macros_dir=tmp_path,
        wait_fn=fake_wait,
    )
    completed_cont = runner_false.play_blocking(playlist_cont, base_dir=tmp_path)
    assert completed_cont == 2
    assert fake_stop_false.calls == [
        ("One", 2, 1.5),
        ("Bad", 1, 1.0),
        ("Two", 3, 0.8),
    ]


def test_playlist_player_loop_stops_cooperatively(tmp_path: Path) -> None:
    doc_path = (tmp_path / "loop.macker.json").resolve()
    docs = {doc_path: _kb_doc("Loop")}
    stopped_ev = threading.Event()
    runner_ref: list[MacroPlaylistPlayer] = []

    def on_call(_doc: MacroDocument, count: int) -> None:
        if count >= 3:
            runner_ref[0].stop(wait=False)
            stopped_ev.set()

    fake = _FakePlayerService(on_call=on_call)
    runner = MacroPlaylistPlayer(
        fake,  # type: ignore[arg-type]
        loader=lambda p: docs[p.resolve()],
        macros_dir=tmp_path,
        wait_fn=lambda _t, ev: ev is None or not ev.is_set(),
    )
    runner_ref.append(runner)

    playlist = MacroPlaylist(
        name="Loop",
        steps=[PlaylistStep(macro_path="loop.macker.json", repeat=1, delay_after_ms=10)],
        loop=True,
    )
    assert runner.play(playlist, base_dir=tmp_path) is True
    assert stopped_ev.wait(timeout=2.0)
    runner.stop(wait=True)
    assert runner.state == "idle"
    assert runner.is_running is False
    assert len(fake.calls) == 3
    assert fake.stop_called >= 1
