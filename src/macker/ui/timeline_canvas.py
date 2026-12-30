"""Canvas visual estilo Gantt / Piano Roll para a timeline de macros em QPainter puro."""

from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QAbstractScrollArea, QMenu, QToolTip

from macker.core.editor import TimelineItem
from macker.core.i18n import tr
from macker.core.recorder import LiveRecordingSnapshot
from macker.models import SubLoopBlock, TimelineMarker
from macker.ui.theme import get_tokens, normalize_theme

DragMode = Literal["move", "resize_left", "resize_right"]
LaneKey = tuple[int, bool]

RULER_HEIGHT = 28
LANE_HEADER_WIDTH = 112
LANE_HEIGHT = 30
MIN_BAR_WIDTH = 8.0
RESIZE_HANDLE_PX = 6.0
RESIZE_ENABLE_MIN_WIDTH = 18.0
SUBROW_PAD_Y = 3.0
DRAG_THRESHOLD_PX = 3.0

MIN_PX_PER_MS = 0.02
MAX_PX_PER_MS = 2.0
DEFAULT_PX_PER_MS = 0.15
MAX_VIRTUAL_PX = 10_000_000.0

TICK_STEPS_MS: tuple[int, ...] = (
    10,
    50,
    100,
    500,
    1_000,
    5_000,
    10_000,
    60_000,
)

_MOUSE_EVENT_PRIORITY: dict[str, int] = {
    "move": 0,
    "wheel": 1,
    "up": 2,
    "down": 3,
}

_WAIT_LANE_IDX = -1
_WAIT_LANE_KEY: LaneKey = (-1, False)
_SUB_LOOP_BADGE_HEIGHT = 16.0
_SUB_LOOP_BADGE_TOP_PAD = 2.0
_MARKER_FLAG_HEIGHT = 14.0
_MARKER_FLAG_TOP_PAD = 2.0


def _tr_fallback(translated: str, key: str, default: str, **kwargs: object) -> str:
    """Usa fallback local apenas enquanto a chave ainda não constar no catálogo i18n."""
    template = default if translated == key else translated
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, ValueError, IndexError):
        return template


def _tr_or(key: str, default: str, **kwargs: object) -> str:
    """Traduz via ``tr()`` usando texto padrão caso a chave ainda não exista no catálogo."""
    translated = tr(key)
    template = default if translated == key else translated
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, ValueError, IndexError):
        return template


def _snap_value(value: float, snap_ms: int) -> int:
    if snap_ms <= 0:
        return int(round(value))
    return int(round(value / snap_ms) * snap_ms)


def compute_drag_timing(
    orig_start_ms: int,
    orig_duration_ms: int,
    delta_ms: int,
    mode: str,
    snap_ms: int = 10,
) -> tuple[int, int]:
    """Calcula ``(new_start_ms, new_duration_ms)`` com snap opcional e clamping seguro."""
    safe_start = max(0, int(orig_start_ms))
    safe_dur = max(1, int(orig_duration_ms))
    safe_delta = int(delta_ms)
    safe_snap = int(snap_ms)

    if mode == "move":
        new_start = max(0, _snap_value(safe_start + safe_delta, safe_snap))
        return new_start, safe_dur

    if mode == "resize_right":
        new_end = _snap_value(safe_start + safe_dur + safe_delta, safe_snap)
        new_dur = max(1, new_end - safe_start)
        return safe_start, new_dur

    if mode == "resize_left":
        orig_end = safe_start + safe_dur
        snapped_start = _snap_value(safe_start + safe_delta, safe_snap)
        new_start = max(0, min(orig_end - 1, snapped_start))
        new_dur = orig_end - new_start
        return new_start, new_dur

    raise ValueError(f"Modo de drag inválido: {mode!r}")


def _contrast_text_color(bg: QColor) -> QColor:
    """Retorna cor de texto legível (clara ou escura) sobre ``bg``."""
    lum = 0.2126 * bg.redF() + 0.7152 * bg.greenF() + 0.0722 * bg.blueF()
    return QColor("#111113") if lum > 0.56 else QColor("#FFFFFF")


def _choose_tick_step_ms(px_per_ms: float, min_spacing_px: float = 64.0) -> int:
    safe_scale = max(1e-6, px_per_ms)
    for step in TICK_STEPS_MS:
        if step * safe_scale >= min_spacing_px:
            return step
    base = TICK_STEPS_MS[-1]
    multiplier = 1
    while base * multiplier * safe_scale < min_spacing_px:
        multiplier *= 2
    return base * multiplier


def _format_tick_label(ms: int) -> str:
    if ms < 1_000:
        return f"{ms} ms"
    if ms % 60_000 == 0:
        return f"{ms // 60_000}m"
    if ms % 1_000 == 0:
        return f"{ms // 1_000}s"
    return f"{ms / 1_000.0:.1f}s"


@dataclass(frozen=True, slots=True)
class _BarEntry:
    item: TimelineItem
    lane_idx: int
    sub_row: int
    start_ms: int
    duration_ms: int
    end_ms: int


@dataclass(slots=True)
class _KeyboardLane:
    key: LaneKey
    label: str
    sub_row_count: int
    y_top: float
    height: float
    entries: list[_BarEntry]
    starts: list[int]
    max_ends: list[int]


class TimelineCanvasWidget(QAbstractScrollArea):
    """Widget Gantt / Piano Roll em ``QPainter`` puro com raias por tecla e Live Feed."""

    selection_changed = Signal(list)  # list[str]
    timing_committed = Signal(str, int, int)  # action_id, new_start_ms, new_duration_ms
    multi_shift_committed = Signal(list, int)  # action_ids, delta_ms
    action_activated = Signal(str)  # action_id
    read_only_hint = Signal(str)  # mensagem para MouseEvent somente leitura
    delete_requested = Signal()

    playhead_changed = Signal(int)  # ms
    play_from_requested = Signal(int)  # ms
    range_changed = Signal(object)  # tuple[int, int] | None
    marker_selected = Signal(str)  # marker_id
    sub_loop_selected = Signal(str)  # sub_loop_id
    marker_add_requested = Signal(int)  # ms

    ruler_height: int = RULER_HEIGHT
    lane_header_width: int = LANE_HEADER_WIDTH
    lane_height: int = LANE_HEIGHT
    min_bar_width: float = MIN_BAR_WIDTH
    resize_handle_px: float = RESIZE_HANDLE_PX

    def __init__(self, theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self._theme: str = normalize_theme(theme)
        self._busy: bool = False
        self._locked: bool = False
        self._snap_ms: int = 10
        self._px_per_ms: float = DEFAULT_PX_PER_MS
        self._total_duration_ms: int = 1_000

        self._items: list[TimelineItem] = []
        self._live_hold_meta: dict[str, tuple[int, bool, str]] = {}
        self._kb_lanes: list[_KeyboardLane] = []
        self._wait_lane: _KeyboardLane | None = None
        self._entry_by_id: dict[str, _BarEntry] = {}
        self._mouse_items: list[TimelineItem] = []
        self._mouse_times: list[int] = []
        self._mouse_y_top: float = 0.0
        self._total_lanes_height: float = 0.0

        self._playhead_ms: int | None = None
        self._scrubbing_playhead: bool = False
        self._range_selection: tuple[int, int] | None = None
        self._markers: list[TimelineMarker] = []
        self._sub_loops: list[SubLoopBlock] = []

        self._h_scroll_scale: float = 1.0
        self._v_scroll_scale: float = 1.0

        self._selected_ids: list[str] = []
        self._selected_set: set[str] = set()
        self._hovered_id: str | None = None

        self._drag_item_id: str | None = None
        self._drag_mode: DragMode | None = None
        self._drag_origin_x: float = 0.0
        self._drag_orig_start_ms: int = 0
        self._drag_orig_duration_ms: int = 1
        self._drag_preview_start_ms: int = 0
        self._drag_preview_duration_ms: int = 1
        self._drag_moved: bool = False
        self._multi_drag_origins: dict[str, int] = {}
        self._multi_drag_delta_ms: int = 0
        self._pending_collapse_id: str | None = None

        self._marquee_armed: bool = False
        self._marquee_active: bool = False
        self._marquee_origin: QPointF = QPointF()
        self._marquee_current: QPointF = QPointF()
        self._marquee_additive: bool = False
        self._marquee_base_selection: list[str] = []
        self._marquee_initial_selection: list[str] = []

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)

        self._update_scrollbars()

    # ------------------------------------------------------------------
    # API Pública
    # ------------------------------------------------------------------

    def set_items(
        self,
        items: Sequence[TimelineItem],
        total_duration_ms: int | None = None,
    ) -> None:
        self._live_hold_meta.clear()
        self._apply_items(items, total_duration_ms=total_duration_ms)

    def set_live_snapshot(
        self,
        snapshot: LiveRecordingSnapshot,
        *,
        keyboard_only: bool = False,
    ) -> None:
        new_items: list[TimelineItem] = []
        hold_meta: dict[str, tuple[int, bool, str]] = {}

        for action in snapshot.keyboard_actions:
            new_items.append(
                TimelineItem(
                    item_id=action.id,
                    category="keyboard",
                    label=action.key_name,
                    start_ms=action.start_ms,
                    duration_ms=action.duration_ms,
                    editable=True,
                    is_live=False,
                    keyboard_action=action,
                )
            )

        for hold in snapshot.active_keys:
            hold_meta[hold.id] = (int(hold.vk_code), bool(hold.extended), hold.key_name)
            new_items.append(
                TimelineItem(
                    item_id=hold.id,
                    category="keyboard",
                    label=hold.key_name,
                    start_ms=hold.start_ms,
                    duration_ms=max(1, hold.current_duration_ms),
                    editable=False,
                    is_live=True,
                )
            )

        if not keyboard_only:
            for ev in snapshot.mouse_events:
                new_items.append(
                    TimelineItem(
                        item_id=ev.id,
                        category="mouse",
                        label=ev.describe(),
                        start_ms=ev.timestamp_ms,
                        duration_ms=None,
                        editable=False,
                        is_live=False,
                        mouse_event=ev,
                    )
                )

        self._live_hold_meta = hold_meta
        self._apply_items(new_items, total_duration_ms=max(1, int(snapshot.elapsed_ms)))

    def set_selected_ids(
        self,
        item_ids: Sequence[str],
        *,
        emit: bool = False,
    ) -> None:
        deduped: list[str] = []
        seen: set[str] = set()
        for raw_id in item_ids:
            if raw_id and raw_id not in seen:
                seen.add(raw_id)
                deduped.append(raw_id)
        changed = deduped != self._selected_ids
        self._selected_ids = deduped
        self._selected_set = seen
        if changed:
            self.viewport().update()
            if emit:
                self.selection_changed.emit(list(self._selected_ids))

    def selected_ids(self) -> list[str]:
        return list(self._selected_ids)

    def set_theme(self, theme: str) -> None:
        self._theme = normalize_theme(theme)
        self.viewport().update()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        if self._busy:
            self._cancel_all_drags()
        self.viewport().unsetCursor()
        self.viewport().update()

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        if self._locked:
            self._cancel_all_drags()
        self.viewport().unsetCursor()
        self.viewport().update()

    def is_locked(self) -> bool:
        return self._locked

    def set_playhead_ms(self, ms: int | None, *, auto_scroll: bool = False) -> None:
        if ms is None:
            self._playhead_ms = None
            self.viewport().update()
            return
        clamped = max(0, int(ms))
        self._playhead_ms = clamped
        if auto_scroll:
            header_w = float(self.lane_header_width)
            vp_w = float(self.viewport().width())
            content_w = max(1.0, vp_w - header_w)
            px = self._ms_to_x(float(clamped))
            if px < header_w or px > vp_w - 8.0:
                target_scroll = float(clamped) * self._px_per_ms - content_w * 0.25
                self._set_scroll_x_px(target_scroll)
        self.viewport().update()

    def playhead_ms(self) -> int | None:
        return self._playhead_ms

    def set_range_selection(self, start_ms: int, end_ms: int) -> None:
        a = max(0, int(start_ms))
        b = max(0, int(end_ms))
        if a > b:
            a, b = b, a
        if a == b:
            self._range_selection = None
        else:
            self._range_selection = (a, b)
        self.viewport().update()

    def clear_range_selection(self) -> None:
        self._range_selection = None
        self.viewport().update()

    def range_selection(self) -> tuple[int, int] | None:
        return self._range_selection

    def set_markers(self, markers: Sequence[TimelineMarker]) -> None:
        self._markers = sorted(markers, key=lambda m: (m.time_ms, m.id))
        self.viewport().update()

    def set_sub_loops(self, sub_loops: Sequence[SubLoopBlock]) -> None:
        self._sub_loops = sorted(sub_loops, key=lambda s: (s.start_ms, s.end_ms, s.id))
        self.viewport().update()

    def set_snap_ms(self, snap_ms: int) -> None:
        self._snap_ms = max(0, int(snap_ms))

    def snap_ms(self) -> int:
        return self._snap_ms

    def px_per_ms(self) -> float:
        return self._px_per_ms

    def set_px_per_ms(self, value: float) -> None:
        if not math.isfinite(value):
            return
        clamped = max(MIN_PX_PER_MS, min(MAX_PX_PER_MS, float(value)))
        if math.isclose(clamped, self._px_per_ms, rel_tol=1e-9, abs_tol=1e-9):
            return
        self._px_per_ms = clamped
        self._update_scrollbars()
        self.viewport().update()

    def zoom_in(self) -> None:
        self.set_px_per_ms(self._px_per_ms * 1.25)

    def zoom_out(self) -> None:
        self.set_px_per_ms(self._px_per_ms / 1.25)

    def zoom_to_fit(self) -> None:
        avail_w = max(60.0, float(self.viewport().width() - self.lane_header_width - 24))
        span_ms = max(1.0, float(self._total_duration_ms))
        self.set_px_per_ms(avail_w / span_ms)
        self.horizontalScrollBar().setValue(0)
        self.viewport().update()

    # ------------------------------------------------------------------
    # Helpers de inspeção (úteis para UI e testes)
    # ------------------------------------------------------------------

    def lane_count(self) -> int:
        return (
            len(self._kb_lanes)
            + (1 if self._wait_lane is not None else 0)
            + (1 if self._mouse_items else 0)
        )

    def lane_keys(self) -> list[LaneKey]:
        return [lane.key for lane in self._kb_lanes]

    def has_wait_lane(self) -> bool:
        return self._wait_lane is not None

    def has_mouse_lane(self) -> bool:
        return bool(self._mouse_items)

    def bar_rect_for_action(self, action_id: str) -> QRectF | None:
        entry = self._entry_by_id.get(action_id)
        if entry is None:
            return None
        return self._entry_rect(entry)

    def sizeHint(self) -> QSize:
        return QSize(640, 220)

    # ------------------------------------------------------------------
    # Construção de raias e índices bisect O(log N + K)
    # ------------------------------------------------------------------

    def _lane_identity(self, item: TimelineItem) -> tuple[LaneKey, str]:
        if item.keyboard_action is not None:
            act = item.keyboard_action
            return (int(act.vk_code), bool(act.extended)), act.key_name
        meta = self._live_hold_meta.get(item.item_id)
        if meta is not None:
            vk, ext, name = meta
            return (vk, ext), name
        # Fallback determinístico sem colidir com vk_code >= 0 nem sentinelas curtas
        synth_vk = -100 - (sum(ord(ch) for ch in item.label) % 10_000)
        return (synth_vk, False), item.label

    def _apply_items(
        self,
        items: Sequence[TimelineItem],
        *,
        total_duration_ms: int | None = None,
    ) -> None:
        if self._drag_item_id is not None:
            self._cancel_drag()

        self._items = list(items)
        kb_grouped: dict[LaneKey, list[TimelineItem]] = {}
        lane_labels: dict[LaneKey, str] = {}
        lane_first_ms: dict[LaneKey, int] = {}
        wait_items: list[TimelineItem] = []
        mouse_items: list[TimelineItem] = []

        max_end = 1
        for item in self._items:
            if item.category == "keyboard":
                start = max(0, int(item.start_ms))
                dur = max(1, int(item.duration_ms or 1))
                end = start + dur
                if end > max_end:
                    max_end = end

                key, label = self._lane_identity(item)
                if key not in kb_grouped:
                    kb_grouped[key] = []
                    lane_labels[key] = label
                    lane_first_ms[key] = start
                elif start < lane_first_ms[key]:
                    lane_first_ms[key] = start
                kb_grouped[key].append(item)
            elif item.category == "wait":
                start = max(0, int(item.start_ms))
                dur = max(1, int(item.duration_ms or 1))
                end = start + dur
                if end > max_end:
                    max_end = end
                wait_items.append(item)
            else:
                t = max(0, int(item.start_ms))
                if t > max_end:
                    max_end = t
                mouse_items.append(item)

        if total_duration_ms is not None and total_duration_ms > 0:
            self._total_duration_ms = max(max_end, int(total_duration_ms))
        else:
            self._total_duration_ms = max_end

        ordered_keys = sorted(
            kb_grouped.keys(),
            key=lambda k: (lane_first_ms[k], k[0], k[1]),
        )

        lanes: list[_KeyboardLane] = []
        entry_by_id: dict[str, _BarEntry] = {}
        y_cursor = 0.0

        for lane_idx, key in enumerate(ordered_keys):
            lane = self._build_duration_lane(
                lane_idx=lane_idx,
                key=key,
                label=lane_labels[key],
                raw_items=kb_grouped[key],
                y_top=y_cursor,
                entry_by_id=entry_by_id,
            )
            lanes.append(lane)
            y_cursor += lane.height

        wait_lane: _KeyboardLane | None = None
        if wait_items:
            wait_label = _tr_fallback(
                tr("timeline_canvas.wait_lane"),
                "timeline_canvas.wait_lane",
                "Pausas",
            )
            wait_lane = self._build_duration_lane(
                lane_idx=_WAIT_LANE_IDX,
                key=_WAIT_LANE_KEY,
                label=wait_label,
                raw_items=wait_items,
                y_top=y_cursor,
                entry_by_id=entry_by_id,
            )
            y_cursor += wait_lane.height

        mouse_items.sort(key=lambda it: (max(0, int(it.start_ms)), it.item_id))
        self._kb_lanes = lanes
        self._wait_lane = wait_lane
        self._entry_by_id = entry_by_id
        self._mouse_items = mouse_items
        self._mouse_times = [max(0, int(it.start_ms)) for it in mouse_items]
        self._mouse_y_top = y_cursor
        self._total_lanes_height = y_cursor + (float(self.lane_height) if mouse_items else 0.0)

        self._update_scrollbars()
        self.viewport().update()

    def _build_duration_lane(
        self,
        *,
        lane_idx: int,
        key: LaneKey,
        label: str,
        raw_items: Sequence[TimelineItem],
        y_top: float,
        entry_by_id: dict[str, _BarEntry],
    ) -> _KeyboardLane:
        sorted_items = sorted(
            raw_items,
            key=lambda it: (
                max(0, int(it.start_ms)),
                max(0, int(it.start_ms)) + max(1, int(it.duration_ms or 1)),
                it.item_id,
            ),
        )
        sub_row_ends: list[int] = []
        entries: list[_BarEntry] = []
        starts: list[int] = []
        max_ends: list[int] = []
        running_max_end = 0

        for it in sorted_items:
            start = max(0, int(it.start_ms))
            dur = max(1, int(it.duration_ms or 1))
            end = start + dur

            assigned_row = -1
            for r_idx, r_end in enumerate(sub_row_ends):
                if r_end <= start:
                    assigned_row = r_idx
                    sub_row_ends[r_idx] = end
                    break
            if assigned_row < 0:
                assigned_row = len(sub_row_ends)
                sub_row_ends.append(end)

            entry = _BarEntry(
                item=it,
                lane_idx=lane_idx,
                sub_row=assigned_row,
                start_ms=start,
                duration_ms=dur,
                end_ms=end,
            )
            entries.append(entry)
            starts.append(start)
            if end > running_max_end:
                running_max_end = end
            max_ends.append(running_max_end)
            entry_by_id[it.item_id] = entry

        sub_row_count = max(1, len(sub_row_ends))
        lane_h = float(sub_row_count * self.lane_height)
        return _KeyboardLane(
            key=key,
            label=label,
            sub_row_count=sub_row_count,
            y_top=y_top,
            height=lane_h,
            entries=entries,
            starts=starts,
            max_ends=max_ends,
        )

    # ------------------------------------------------------------------
    # Conversão de coordenadas e scroll seguro contra overflow int32
    # ------------------------------------------------------------------

    def _update_scrollbars(self) -> None:
        vp = self.viewport()
        view_w = max(1, vp.width() - self.lane_header_width)
        view_h = max(1, vp.height() - self.ruler_height)

        content_w = float(self._total_duration_ms) * self._px_per_ms + 40.0
        max_scroll_x = max(0.0, content_w - float(view_w))

        hbar = self.horizontalScrollBar()
        old_x = self._scroll_x_px()
        if max_scroll_x > MAX_VIRTUAL_PX:
            self._h_scroll_scale = max_scroll_x / MAX_VIRTUAL_PX
            h_max = int(MAX_VIRTUAL_PX)
            h_page = max(1, int(round(view_w / self._h_scroll_scale)))
            h_step = max(1, int(round(40.0 / self._h_scroll_scale)))
        else:
            self._h_scroll_scale = 1.0
            h_max = int(math.ceil(max_scroll_x))
            h_page = view_w
            h_step = 40

        hbar.blockSignals(True)
        hbar.setRange(0, h_max)
        hbar.setPageStep(h_page)
        hbar.setSingleStep(h_step)
        new_h_val = (
            max(0, min(h_max, int(round(old_x / self._h_scroll_scale))))
            if h_max > 0
            else 0
        )
        hbar.setValue(new_h_val)
        hbar.blockSignals(False)

        max_scroll_y = max(0.0, self._total_lanes_height - float(view_h))
        vbar = self.verticalScrollBar()
        old_y = self._scroll_y_px()
        if max_scroll_y > MAX_VIRTUAL_PX:
            self._v_scroll_scale = max_scroll_y / MAX_VIRTUAL_PX
            v_max = int(MAX_VIRTUAL_PX)
            v_page = max(1, int(round(view_h / self._v_scroll_scale)))
            v_step = max(1, int(round(float(self.lane_height) / self._v_scroll_scale)))
        else:
            self._v_scroll_scale = 1.0
            v_max = int(math.ceil(max_scroll_y))
            v_page = view_h
            v_step = self.lane_height

        vbar.blockSignals(True)
        vbar.setRange(0, v_max)
        vbar.setPageStep(v_page)
        vbar.setSingleStep(v_step)
        new_v_val = (
            max(0, min(v_max, int(round(old_y / self._v_scroll_scale))))
            if v_max > 0
            else 0
        )
        vbar.setValue(new_v_val)
        vbar.blockSignals(False)

    def _scroll_x_px(self) -> float:
        return float(self.horizontalScrollBar().value()) * self._h_scroll_scale

    def _set_scroll_x_px(self, px: float) -> None:
        hbar = self.horizontalScrollBar()
        h_max = hbar.maximum()
        if h_max <= 0:
            hbar.setValue(0)
            return
        val = max(0, min(h_max, int(round(max(0.0, px) / self._h_scroll_scale))))
        hbar.setValue(val)

    def _scroll_y_px(self) -> float:
        return float(self.verticalScrollBar().value()) * self._v_scroll_scale

    def _ms_to_x(self, ms: float) -> float:
        return float(self.lane_header_width) + (ms * self._px_per_ms) - self._scroll_x_px()

    def _x_to_ms(self, x: float) -> float:
        return (x - float(self.lane_header_width) + self._scroll_x_px()) / self._px_per_ms

    def _entry_rect(self, entry: _BarEntry) -> QRectF:
        eid = entry.item.item_id
        if self._multi_drag_origins and eid in self._multi_drag_origins:
            start_ms = max(0, self._multi_drag_origins[eid] + self._multi_drag_delta_ms)
            dur_ms = entry.duration_ms
        elif self._drag_item_id == eid:
            start_ms = self._drag_preview_start_ms
            dur_ms = self._drag_preview_duration_ms
        else:
            start_ms = entry.start_ms
            dur_ms = entry.duration_ms
        if entry.lane_idx == _WAIT_LANE_IDX:
            if self._wait_lane is None:
                return QRectF()
            lane = self._wait_lane
        else:
            lane = self._kb_lanes[entry.lane_idx]
        x = self._ms_to_x(float(start_ms))
        w = max(self.min_bar_width, float(dur_ms) * self._px_per_ms)
        y = (
            float(self.ruler_height)
            + lane.y_top
            + float(entry.sub_row * self.lane_height)
            + SUBROW_PAD_Y
            - self._scroll_y_px()
        )
        h = max(8.0, float(self.lane_height) - 2.0 * SUBROW_PAD_Y)
        return QRectF(x, y, w, h)

    def _visible_entry_slice(
        self,
        lane: _KeyboardLane,
        vis_start_ms: float,
        vis_end_ms: float,
    ) -> tuple[int, int]:
        if not lane.entries:
            return 0, 0
        pad_ms = self.min_bar_width / max(1e-6, self._px_per_ms)
        lo_ms = int(math.floor(vis_start_ms - pad_ms))
        hi_ms = int(math.ceil(vis_end_ms + 2.0))
        end_idx = bisect.bisect_right(lane.starts, hi_ms)
        start_idx = bisect.bisect_left(lane.max_ends, lo_ms, 0, end_idx)
        return start_idx, end_idx

    # ------------------------------------------------------------------
    # Hit testing
    # ------------------------------------------------------------------

    def _is_in_ruler(self, pos: QPointF) -> bool:
        return (
            pos.x() >= float(self.lane_header_width)
            and 0.0 <= pos.y() < float(self.ruler_height)
        )

    def _marker_flag_rect(self, marker: TimelineMarker) -> QRectF:
        fm = QFontMetricsF(QFont("Segoe UI", 8))
        text_w = fm.horizontalAdvance(marker.label)
        flag_w = max(18.0, min(116.0, text_w + 10.0))
        mx = self._ms_to_x(float(marker.time_ms))
        return QRectF(mx, _MARKER_FLAG_TOP_PAD, flag_w, _MARKER_FLAG_HEIGHT)

    def _sub_loop_badge_text(self, block: SubLoopBlock) -> str:
        if block.label:
            return f"{block.label} ({block.repeats}x)"
        return f"{block.repeats}x"

    def _sub_loop_badge_rect(self, block: SubLoopBlock) -> QRectF:
        x1 = self._ms_to_x(float(block.start_ms))
        x2 = self._ms_to_x(float(block.end_ms))
        span_w = max(0.0, x2 - x1)
        fm = QFontMetricsF(QFont("Segoe UI", 8))
        text_w = fm.horizontalAdvance(self._sub_loop_badge_text(block))
        max_w = max(24.0, min(140.0, span_w - 4.0)) if span_w > 28.0 else max(24.0, text_w + 10.0)
        badge_w = min(max_w, max(24.0, text_w + 10.0))
        return QRectF(
            x1 + 2.0,
            float(self.ruler_height) + _SUB_LOOP_BADGE_TOP_PAD,
            badge_w,
            _SUB_LOOP_BADGE_HEIGHT,
        )

    def _hit_test_marker(self, pos: QPointF) -> TimelineMarker | None:
        if not self._markers or not self._is_in_ruler(pos):
            return None
        for marker in reversed(self._markers):
            rect = self._marker_flag_rect(marker)
            if rect.contains(pos):
                return marker
        return None

    def _hit_test_sub_loop_badge(self, pos: QPointF) -> SubLoopBlock | None:
        if not self._sub_loops:
            return None
        if pos.x() < float(self.lane_header_width) or pos.y() < float(self.ruler_height):
            return None
        for block in reversed(self._sub_loops):
            rect = self._sub_loop_badge_rect(block)
            if rect.contains(pos):
                return block
        return None

    def _hit_test_keyboard(self, pos: QPointF) -> tuple[_BarEntry, DragMode] | None:
        if pos.x() < self.lane_header_width or pos.y() < self.ruler_height:
            return None
        doc_y = pos.y() - float(self.ruler_height) + self._scroll_y_px()
        target_lane: _KeyboardLane | None = None
        for lane in self._kb_lanes:
            if lane.y_top <= doc_y < lane.y_top + lane.height:
                target_lane = lane
                break
        if (
            target_lane is None
            and self._wait_lane is not None
            and self._wait_lane.y_top <= doc_y < self._wait_lane.y_top + self._wait_lane.height
        ):
            target_lane = self._wait_lane
        if target_lane is None:
            return None

        vis_start_ms = self._x_to_ms(pos.x() - 2.0)
        vis_end_ms = self._x_to_ms(pos.x() + 2.0)
        start_idx, end_idx = self._visible_entry_slice(target_lane, vis_start_ms, vis_end_ms)

        # Itera de trás pra frente para respeitar ordem visual superior em empates
        for idx in range(end_idx - 1, start_idx - 1, -1):
            entry = target_lane.entries[idx]
            rect = self._entry_rect(entry)
            if rect.contains(pos):
                if rect.width() >= RESIZE_ENABLE_MIN_WIDTH:
                    if pos.x() - rect.left() <= self.resize_handle_px:
                        return entry, "resize_left"
                    if rect.right() - pos.x() <= self.resize_handle_px:
                        return entry, "resize_right"
                return entry, "move"
        return None

    def _hit_test_mouse(self, pos: QPointF) -> TimelineItem | None:
        if not self._mouse_items:
            return None
        if pos.x() < self.lane_header_width or pos.y() < self.ruler_height:
            return None
        doc_y = pos.y() - float(self.ruler_height) + self._scroll_y_px()
        if not (self._mouse_y_top <= doc_y < self._mouse_y_top + float(self.lane_height)):
            return None

        tol_px = 4.0
        lo_ms = int(math.floor(self._x_to_ms(pos.x() - tol_px)))
        hi_ms = int(math.ceil(self._x_to_ms(pos.x() + tol_px)))
        lo = bisect.bisect_left(self._mouse_times, lo_ms)
        hi = bisect.bisect_right(self._mouse_times, hi_ms)

        best_item: TimelineItem | None = None
        best_rank: tuple[int, float] = (-1, float("inf"))
        for idx in range(lo, hi):
            item = self._mouse_items[idx]
            ev_x = self._ms_to_x(float(self._mouse_times[idx]))
            dist = abs(pos.x() - ev_x)
            if dist <= tol_px:
                ev_type = item.mouse_event.event_type if item.mouse_event else "move"
                prio = _MOUSE_EVENT_PRIORITY.get(ev_type, 0)
                if prio > best_rank[0] or (prio == best_rank[0] and dist < best_rank[1]):
                    best_rank = (prio, dist)
                    best_item = item
        return best_item

    # ------------------------------------------------------------------
    # Drag helpers
    # ------------------------------------------------------------------

    def _clear_drag(self) -> None:
        self._drag_item_id = None
        self._drag_mode = None
        self._drag_origin_x = 0.0
        self._drag_orig_start_ms = 0
        self._drag_orig_duration_ms = 1
        self._drag_preview_start_ms = 0
        self._drag_preview_duration_ms = 1
        self._drag_moved = False
        self._multi_drag_origins = {}
        self._multi_drag_delta_ms = 0
        self._pending_collapse_id = None

    def _cancel_drag(self) -> None:
        if self._drag_item_id is None:
            return
        self._clear_drag()
        self.viewport().unsetCursor()
        self.viewport().update()

    def _clear_marquee(self) -> None:
        self._marquee_armed = False
        self._marquee_active = False
        self._marquee_origin = QPointF()
        self._marquee_current = QPointF()
        self._marquee_additive = False
        self._marquee_base_selection = []
        self._marquee_initial_selection = []

    def _cancel_marquee(self) -> None:
        if not self._marquee_armed and not self._marquee_active:
            return
        restore_sel = list(self._marquee_initial_selection)
        was_active = self._marquee_active
        self._clear_marquee()
        if was_active:
            self.set_selected_ids(restore_sel, emit=False)
        self.viewport().update()

    def _cancel_all_drags(self) -> None:
        if self._drag_item_id is not None:
            self._cancel_drag()
        if self._marquee_armed or self._marquee_active:
            self._cancel_marquee()
        if self._scrubbing_playhead:
            self._scrubbing_playhead = False
            self.viewport().unsetCursor()
            self.viewport().update()

    def _has_active_gesture(self) -> bool:
        return (
            self._drag_item_id is not None
            or self._marquee_armed
            or self._marquee_active
            or self._scrubbing_playhead
        )

    def _set_range_start_a(self, ms: int) -> None:
        start = max(0, int(ms))
        if self._range_selection is not None:
            cur_end = self._range_selection[1]
            if start < cur_end:
                self._range_selection = (start, cur_end)
            elif start > cur_end:
                self._range_selection = (cur_end, start)
            else:
                self._range_selection = (start, start + 1)
        else:
            fallback_end = max(start + 1, self._total_duration_ms)
            self._range_selection = (start, fallback_end)
        self.viewport().update()
        self.range_changed.emit(self._range_selection)

    def _set_range_end_b(self, ms: int) -> None:
        end = max(0, int(ms))
        if self._range_selection is not None:
            cur_start = self._range_selection[0]
            if end > cur_start:
                self._range_selection = (cur_start, end)
            elif end < cur_start:
                self._range_selection = (end, cur_start)
            else:
                self._range_selection = (max(0, end - 1), end if end > 0 else 1)
        else:
            self._range_selection = (0, max(1, end))
        self.viewport().update()
        self.range_changed.emit(self._range_selection)

    def _build_ruler_context_menu(self, ms: int) -> QMenu:
        menu = QMenu(self)
        act_play = menu.addAction(
            _tr_fallback(
                tr("timeline_canvas.ctx_play_from"),
                "timeline_canvas.ctx_play_from",
                "Tocar daqui",
            )
        )
        act_play.setEnabled(not self._busy)
        act_play.triggered.connect(lambda: self.play_from_requested.emit(ms))

        menu.addSeparator()
        act_a = menu.addAction(
            _tr_fallback(
                tr("timeline_canvas.ctx_set_start_a"),
                "timeline_canvas.ctx_set_start_a",
                "Definir início A",
            )
        )
        act_a.triggered.connect(lambda: self._set_range_start_a(ms))

        act_b = menu.addAction(
            _tr_fallback(
                tr("timeline_canvas.ctx_set_end_b"),
                "timeline_canvas.ctx_set_end_b",
                "Definir fim B",
            )
        )
        act_b.triggered.connect(lambda: self._set_range_end_b(ms))

        act_clear = menu.addAction(
            _tr_fallback(
                tr("timeline_canvas.ctx_clear_range"),
                "timeline_canvas.ctx_clear_range",
                "Limpar trecho [A..B]",
            )
        )
        act_clear.setEnabled(self._range_selection is not None)
        act_clear.triggered.connect(self._on_ctx_clear_range)

        menu.addSeparator()
        act_marker = menu.addAction(
            _tr_fallback(
                tr("timeline_canvas.ctx_add_marker"),
                "timeline_canvas.ctx_add_marker",
                "Adicionar marcador aqui",
            )
        )
        act_marker.setEnabled(not self._busy and not self._locked)
        act_marker.triggered.connect(lambda: self.marker_add_requested.emit(ms))
        return menu

    def _on_ctx_clear_range(self) -> None:
        self.clear_range_selection()
        self.range_changed.emit(None)

    def _marquee_rect(self) -> QRectF:
        return QRectF(self._marquee_origin, self._marquee_current).normalized()

    def _collect_marquee_hits(self, rect: QRectF) -> list[str]:
        vis_start_ms = max(0.0, self._x_to_ms(rect.left() - 2.0))
        vis_end_ms = self._x_to_ms(rect.right() + 2.0)
        ruler_h = float(self.ruler_height)
        scroll_y = self._scroll_y_px()
        hits: list[str] = []

        lanes: list[_KeyboardLane] = list(self._kb_lanes)
        if self._wait_lane is not None:
            lanes.append(self._wait_lane)

        for lane in lanes:
            y_top = ruler_h + lane.y_top - scroll_y
            y_bot = y_top + lane.height
            if y_bot < rect.top() or y_top > rect.bottom():
                continue
            start_idx, end_idx = self._visible_entry_slice(lane, vis_start_ms, vis_end_ms)
            for idx in range(start_idx, end_idx):
                entry = lane.entries[idx]
                item = entry.item
                if not item.editable or item.is_live:
                    continue
                if self._entry_rect(entry).intersects(rect):
                    hits.append(item.item_id)
        return hits

    # ------------------------------------------------------------------
    # Eventos Qt
    # ------------------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_scrollbars()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        del dx, dy
        self.viewport().update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            angle = event.angleDelta().y()
            if angle == 0:
                event.ignore()
                return
            pos = event.position()
            anchor_ms = self._x_to_ms(pos.x())
            factor = 1.25 if angle > 0 else (1.0 / 1.25)
            self.set_px_per_ms(self._px_per_ms * factor)
            new_scroll_px = anchor_ms * self._px_per_ms - (
                pos.x() - float(self.lane_header_width)
            )
            self._set_scroll_x_px(new_scroll_px)
            self.viewport().update()
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position()

        if event.button() == Qt.MouseButton.RightButton:
            if self._has_active_gesture():
                self._cancel_all_drags()
                event.accept()
                return
            if self._is_in_ruler(pos):
                ms = max(0, int(round(self._x_to_ms(pos.x()))))
                menu = self._build_ruler_context_menu(ms)
                menu.exec(event.globalPosition().toPoint())
            event.accept()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        self.setFocus(Qt.FocusReason.MouseFocusReason)

        # Cliques na régua: marcador ou posicionamento/scrubbing do playhead
        if self._is_in_ruler(pos):
            marker_hit = self._hit_test_marker(pos)
            if marker_hit is not None:
                self.marker_selected.emit(marker_hit.id)
                event.accept()
                return
            ms = max(0, int(round(self._x_to_ms(pos.x()))))
            self._playhead_ms = ms
            self._scrubbing_playhead = True
            self.playhead_changed.emit(ms)
            self.viewport().update()
            event.accept()
            return

        # Clique no selo Nx do sub-loop
        sub_loop_hit = self._hit_test_sub_loop_badge(pos)
        if sub_loop_hit is not None:
            self.sub_loop_selected.emit(sub_loop_hit.id)
            event.accept()
            return

        kb_hit = self._hit_test_keyboard(pos)
        if kb_hit is not None:
            entry, mode = kb_hit
            item = entry.item
            deselected = False
            preserve_multi = False
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                if item.item_id in self._selected_set:
                    new_sel = [sid for sid in self._selected_ids if sid != item.item_id]
                    deselected = True
                else:
                    new_sel = [*self._selected_ids, item.item_id]
                self.set_selected_ids(new_sel, emit=True)
            elif (
                item.item_id in self._selected_set
                and len(self._selected_ids) > 1
                and mode == "move"
            ):
                preserve_multi = True
                self._pending_collapse_id = item.item_id
            else:
                self.set_selected_ids([item.item_id], emit=True)

            if (
                not deselected
                and not self._busy
                and not self._locked
                and item.editable
                and not item.is_live
            ):
                self._drag_item_id = item.item_id
                self._drag_mode = mode
                self._drag_origin_x = pos.x()
                self._drag_orig_start_ms = entry.start_ms
                self._drag_orig_duration_ms = entry.duration_ms
                self._drag_preview_start_ms = entry.start_ms
                self._drag_preview_duration_ms = entry.duration_ms
                self._drag_moved = False
                if preserve_multi:
                    self._multi_drag_origins = {
                        sid: e.start_ms
                        for sid in self._selected_ids
                        if (e := self._entry_by_id.get(sid)) is not None
                        and e.item.editable
                        and not e.item.is_live
                    }
                    self._multi_drag_delta_ms = 0
                if mode in ("resize_left", "resize_right"):
                    self.viewport().setCursor(Qt.CursorShape.SizeHorCursor)
                else:
                    self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            self.viewport().update()
            event.accept()
            return

        ms_hit = self._hit_test_mouse(pos)
        if ms_hit is not None:
            self.set_selected_ids([ms_hit.item_id], emit=True)
            self.read_only_hint.emit(
                _tr_or(
                    "timeline_canvas.mouse_read_only",
                    "Eventos de mouse são somente leitura.",
                )
            )
            self.viewport().update()
            event.accept()
            return

        if pos.x() >= self.lane_header_width and pos.y() >= self.ruler_height:
            additive = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self._marquee_armed = True
            self._marquee_active = False
            self._marquee_origin = QPointF(pos)
            self._marquee_current = QPointF(pos)
            self._marquee_additive = additive
            self._marquee_base_selection = list(self._selected_ids) if additive else []
            self._marquee_initial_selection = list(self._selected_ids)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()

        if self._scrubbing_playhead:
            ms = max(0, int(round(self._x_to_ms(pos.x()))))
            if ms != self._playhead_ms:
                self._playhead_ms = ms
                self.playhead_changed.emit(ms)
                self.viewport().update()
            event.accept()
            return

        if self._marquee_armed:
            dist = math.hypot(
                pos.x() - self._marquee_origin.x(),
                pos.y() - self._marquee_origin.y(),
            )
            if not self._marquee_active and dist < DRAG_THRESHOLD_PX:
                event.accept()
                return
            self._marquee_active = True
            self._marquee_current = QPointF(pos)
            hits = self._collect_marquee_hits(self._marquee_rect())
            if self._marquee_additive:
                merged: list[str] = list(self._marquee_base_selection)
                seen = set(merged)
                for hid in hits:
                    if hid not in seen:
                        seen.add(hid)
                        merged.append(hid)
                self.set_selected_ids(merged, emit=False)
            else:
                self.set_selected_ids(hits, emit=False)
            self.viewport().update()
            event.accept()
            return

        if self._drag_item_id is not None and self._drag_mode is not None:
            if self._busy or self._locked:
                self._cancel_drag()
                event.accept()
                return
            dx = pos.x() - self._drag_origin_x
            if not self._drag_moved and abs(dx) < DRAG_THRESHOLD_PX:
                event.accept()
                return
            self._drag_moved = True
            delta_ms = int(round(dx / self._px_per_ms))
            new_start, new_dur = compute_drag_timing(
                self._drag_orig_start_ms,
                self._drag_orig_duration_ms,
                delta_ms,
                self._drag_mode,
                snap_ms=self._snap_ms,
            )
            self._drag_preview_start_ms = new_start
            self._drag_preview_duration_ms = new_dur
            if self._multi_drag_origins:
                self._multi_drag_delta_ms = new_start - self._drag_orig_start_ms
            self.viewport().update()
            event.accept()
            return

        marker_hit = self._hit_test_marker(pos)
        if marker_hit is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            tip = _tr_fallback(
                tr(
                    "timeline_canvas.marker_tooltip",
                    label=marker_hit.label,
                    ms=marker_hit.time_ms,
                ),
                "timeline_canvas.marker_tooltip",
                "{label} • {ms} ms",
                label=marker_hit.label,
                ms=marker_hit.time_ms,
            )
            QToolTip.showText(event.globalPosition().toPoint(), tip, self.viewport())
            event.accept()
            return

        sub_loop_hit = self._hit_test_sub_loop_badge(pos)
        if sub_loop_hit is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            QToolTip.hideText()
            event.accept()
            return

        kb_hit = self._hit_test_keyboard(pos)
        if kb_hit is not None:
            entry, mode = kb_hit
            self._hovered_id = entry.item.item_id
            if (
                not self._busy
                and not self._locked
                and entry.item.editable
                and not entry.item.is_live
            ):
                if mode in ("resize_left", "resize_right"):
                    self.viewport().setCursor(Qt.CursorShape.SizeHorCursor)
                else:
                    self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.viewport().unsetCursor()
            QToolTip.hideText()
            self.viewport().update()
            event.accept()
            return

        ms_hit = self._hit_test_mouse(pos)
        if ms_hit is not None:
            self._hovered_id = ms_hit.item_id
            self.viewport().unsetCursor()
            desc = (
                ms_hit.mouse_event.describe()
                if ms_hit.mouse_event is not None
                else ms_hit.label
            )
            tip = _tr_or(
                "timeline_canvas.mouse_tooltip",
                "{desc} • {ms} ms (somente leitura)",
                desc=desc,
                ms=ms_hit.start_ms,
            )
            QToolTip.showText(event.globalPosition().toPoint(), tip, self.viewport())
            event.accept()
            return

        if self._hovered_id is not None:
            self._hovered_id = None
            self.viewport().update()
        self.viewport().unsetCursor()
        QToolTip.hideText()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            if self._has_active_gesture():
                self._cancel_all_drags()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._scrubbing_playhead:
            self._scrubbing_playhead = False
            self.viewport().unsetCursor()
            self.viewport().update()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._drag_item_id is not None:
            item_id = self._drag_item_id
            orig_start = self._drag_orig_start_ms
            orig_dur = self._drag_orig_duration_ms
            new_start = self._drag_preview_start_ms
            new_dur = self._drag_preview_duration_ms
            moved = self._drag_moved
            blocked = self._busy or self._locked
            multi_ids = list(self._multi_drag_origins.keys())
            multi_delta = self._multi_drag_delta_ms
            pending_collapse = self._pending_collapse_id
            self._clear_drag()
            self.viewport().unsetCursor()
            self.viewport().update()
            if moved and not blocked:
                if len(multi_ids) > 1 and multi_delta != 0:
                    self.multi_shift_committed.emit(multi_ids, multi_delta)
                elif new_start != orig_start or new_dur != orig_dur:
                    self.timing_committed.emit(item_id, new_start, new_dur)
            elif not moved and pending_collapse is not None:
                self.set_selected_ids([pending_collapse], emit=True)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._marquee_armed:
            was_active = self._marquee_active
            additive = self._marquee_additive
            initial_sel = list(self._marquee_initial_selection)
            self._clear_marquee()
            if was_active:
                if self._selected_ids != initial_sel:
                    self.selection_changed.emit(list(self._selected_ids))
            elif not additive and self._selected_ids:
                self.set_selected_ids([], emit=True)
            self.viewport().update()
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseDoubleClickEvent(event)
            return

        pos = event.position()
        if self._is_in_ruler(pos):
            if not self._busy and not self._locked:
                ms = max(0, int(round(self._x_to_ms(pos.x()))))
                self.marker_add_requested.emit(ms)
            event.accept()
            return

        kb_hit = self._hit_test_keyboard(pos)
        if kb_hit is not None:
            entry, _ = kb_hit
            self.set_selected_ids([entry.item.item_id], emit=True)
            if (
                not self._busy
                and not self._locked
                and entry.item.editable
                and not entry.item.is_live
            ):
                self.action_activated.emit(entry.item.item_id)
            event.accept()
            return

        ms_hit = self._hit_test_mouse(pos)
        if ms_hit is not None:
            self.set_selected_ids([ms_hit.item_id], emit=True)
            self.read_only_hint.emit(
                _tr_or(
                    "timeline_canvas.mouse_read_only",
                    "Eventos de mouse são somente leitura.",
                )
            )
            event.accept()
            return

        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._has_active_gesture():
            self._cancel_all_drags()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Delete:
            if (
                self.isVisible()
                and not self._busy
                and not self._locked
                and self._selected_ids
            ):
                self.delete_requested.emit()
                event.accept()
                return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        if self._has_active_gesture():
            self._cancel_all_drags()
        super().focusOutEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered_id is not None:
            self._hovered_id = None
            self.viewport().update()
        self.viewport().unsetCursor()
        QToolTip.hideText()
        super().leaveEvent(event)

    # ------------------------------------------------------------------
    # Renderização QPainter com culling O(log N + K)
    # ------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        vp = self.viewport()
        vp_w = vp.width()
        vp_h = vp.height()
        if vp_w <= 0 or vp_h <= 0:
            return

        t = get_tokens(self._theme)
        bg_input = QColor(t["bg_input"])
        bg_surface = QColor(t["bg_surface"])
        table_alt = QColor(t["table_alt"])
        table_sel = QColor(t["table_sel"])
        border = QColor(t["border"])
        border_strong = QColor(t["border_strong"])
        text_color = QColor(t["text"])
        text_muted = QColor(t["text_muted"])
        accent = QColor(t["accent"])
        warning = QColor(t["warning"])
        bar_kb = QColor(t["bar_kb"])
        bar_live = QColor(t["bar_live"])
        bar_mouse = QColor(t["bar_mouse"])

        header_w = float(self.lane_header_width)
        ruler_h = float(self.ruler_height)
        content_w = max(0.0, float(vp_w) - header_w)
        content_h = max(0.0, float(vp_h) - ruler_h)

        painter = QPainter(vp)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        base_font = QFont("Segoe UI", 9)
        small_font = QFont("Segoe UI", 8)
        bold_font = QFont("Segoe UI", 9)
        bold_font.setBold(True)
        painter.setFont(base_font)

        # Fundo geral da área da timeline
        painter.fillRect(QRectF(0.0, 0.0, float(vp_w), float(vp_h)), bg_input)

        vis_start_ms = max(0.0, self._x_to_ms(header_w))
        vis_end_ms = self._x_to_ms(float(vp_w))
        scroll_y = self._scroll_y_px()
        tick_step = _choose_tick_step_ms(self._px_per_ms)
        first_tick = int(math.floor(vis_start_ms / tick_step)) * tick_step

        # Faixas de fundo e linhas horizontais + grid vertical na área principal
        painter.save()
        painter.setClipRect(QRectF(header_w, ruler_h, content_w, content_h))

        # Stripes horizontais das raias de teclado
        for lane_idx, lane in enumerate(self._kb_lanes):
            y_top = ruler_h + lane.y_top - scroll_y
            y_bot = y_top + lane.height
            if y_bot < ruler_h or y_top > float(vp_h):
                continue
            if lane_idx % 2 == 1:
                painter.fillRect(QRectF(header_w, y_top, content_w, lane.height), table_alt)
            painter.setPen(QPen(border, 1.0))
            painter.drawLine(QPointF(header_w, y_bot), QPointF(float(vp_w), y_bot))

        if self._wait_lane is not None:
            wy_top = ruler_h + self._wait_lane.y_top - scroll_y
            wy_bot = wy_top + self._wait_lane.height
            if wy_bot >= ruler_h and wy_top <= float(vp_h):
                if len(self._kb_lanes) % 2 == 1:
                    painter.fillRect(
                        QRectF(header_w, wy_top, content_w, self._wait_lane.height),
                        table_alt,
                    )
                painter.setPen(QPen(border, 1.0))
                painter.drawLine(QPointF(header_w, wy_bot), QPointF(float(vp_w), wy_bot))

        if self._mouse_items:
            my_top = ruler_h + self._mouse_y_top - scroll_y
            my_bot = my_top + float(self.lane_height)
            mouse_stripe_idx = len(self._kb_lanes) + (1 if self._wait_lane is not None else 0)
            if my_bot >= ruler_h and my_top <= float(vp_h):
                if mouse_stripe_idx % 2 == 1:
                    painter.fillRect(
                        QRectF(header_w, my_top, content_w, float(self.lane_height)),
                        table_alt,
                    )
                painter.setPen(QPen(border, 1.0))
                painter.drawLine(QPointF(header_w, my_bot), QPointF(float(vp_w), my_bot))

        # Linhas verticais de grade
        grid_color = QColor(border)
        grid_color.setAlpha(120)
        painter.setPen(QPen(grid_color, 1.0))
        tick_ms = first_tick
        while True:
            tx = self._ms_to_x(float(tick_ms))
            if tx > float(vp_w) + 1.0:
                break
            if tx >= header_w - 1.0:
                painter.drawLine(QPointF(tx, ruler_h), QPointF(tx, float(vp_h)))
            tick_ms += tick_step

        # Sub-loops sombreados [start_ms, end_ms] atrás das barras
        if self._sub_loops:
            self._paint_sub_loops(
                painter,
                small_font=small_font,
                header_w=header_w,
                ruler_h=ruler_h,
                vp_w=float(vp_w),
                vp_h=float(vp_h),
                vis_start_ms=vis_start_ms,
                vis_end_ms=vis_end_ms,
                accent=accent,
            )

        # Barras de teclado (com culling O(log N + K))
        bar_fm = QFontMetricsF(bold_font)
        painter.setFont(bold_font)
        for lane_idx, lane in enumerate(self._kb_lanes):
            y_top = ruler_h + lane.y_top - scroll_y
            y_bot = y_top + lane.height
            if y_bot < ruler_h or y_top > float(vp_h):
                continue

            start_idx, end_idx = self._visible_entry_slice(lane, vis_start_ms, vis_end_ms)
            drawn_ids: set[str] = set()
            for idx in range(start_idx, end_idx):
                entry = lane.entries[idx]
                drawn_ids.add(entry.item.item_id)
                self._paint_keyboard_bar(
                    painter,
                    entry,
                    bar_fm,
                    bar_kb=bar_kb,
                    bar_live=bar_live,
                    accent=accent,
                    table_sel=table_sel,
                    border_strong=border_strong,
                )

            # Garante que barras sendo arrastadas fiquem desenhadas mesmo fora do slice original
            extra_drag_ids = (
                self._multi_drag_origins.keys()
                if self._multi_drag_origins
                else ([self._drag_item_id] if self._drag_item_id is not None else ())
            )
            for drag_id in extra_drag_ids:
                if drag_id in drawn_ids:
                    continue
                drag_entry = self._entry_by_id.get(drag_id)
                if drag_entry is not None and drag_entry.lane_idx == lane_idx:
                    drag_rect = self._entry_rect(drag_entry)
                    if drag_rect.right() >= header_w and drag_rect.left() <= float(vp_w):
                        self._paint_keyboard_bar(
                            painter,
                            drag_entry,
                            bar_fm,
                            bar_kb=bar_kb,
                            bar_live=bar_live,
                            accent=accent,
                            table_sel=table_sel,
                            border_strong=border_strong,
                        )

        # Raia dedicada de pausas explícitas (WaitAction) com culling O(log N + K)
        if self._wait_lane is not None:
            wy_top = ruler_h + self._wait_lane.y_top - scroll_y
            wy_bot = wy_top + self._wait_lane.height
            if wy_bot >= ruler_h and wy_top <= float(vp_h):
                w_start, w_end = self._visible_entry_slice(
                    self._wait_lane, vis_start_ms, vis_end_ms
                )
                drawn_wait_ids: set[str] = set()
                for idx in range(w_start, w_end):
                    w_entry = self._wait_lane.entries[idx]
                    drawn_wait_ids.add(w_entry.item.item_id)
                    self._paint_wait_bar(
                        painter,
                        w_entry,
                        bar_fm,
                        warning=warning,
                        accent=accent,
                        table_sel=table_sel,
                        text_color=text_color,
                    )
                extra_wait_drag_ids = (
                    self._multi_drag_origins.keys()
                    if self._multi_drag_origins
                    else ([self._drag_item_id] if self._drag_item_id is not None else ())
                )
                for drag_id in extra_wait_drag_ids:
                    if drag_id in drawn_wait_ids:
                        continue
                    drag_entry = self._entry_by_id.get(drag_id)
                    if drag_entry is not None and drag_entry.lane_idx == _WAIT_LANE_IDX:
                        drag_rect = self._entry_rect(drag_entry)
                        if drag_rect.right() >= header_w and drag_rect.left() <= float(vp_w):
                            self._paint_wait_bar(
                                painter,
                                drag_entry,
                                bar_fm,
                                warning=warning,
                                accent=accent,
                                table_sel=table_sel,
                                text_color=text_color,
                            )

        # Faixa de mouse (decimação por pixel x priorizando down/up/wheel sobre move)
        if self._mouse_items:
            self._paint_mouse_lane(
                painter,
                ruler_h=ruler_h,
                vp_h=float(vp_h),
                header_w=header_w,
                vp_w=float(vp_w),
                scroll_y=scroll_y,
                vis_start_ms=vis_start_ms,
                vis_end_ms=vis_end_ms,
                bar_mouse=bar_mouse,
                text_muted=text_muted,
                accent=accent,
            )

        # Estado vazio
        if not self._kb_lanes and self._wait_lane is None and not self._mouse_items:
            painter.setFont(base_font)
            painter.setPen(text_muted)
            empty_msg = _tr_or(
                "timeline_canvas.empty",
                "Nenhuma ação registrada. Grave ou adicione teclas para visualizar a timeline.",
            )
            painter.drawText(
                QRectF(header_w + 16.0, ruler_h + 12.0, max(10.0, content_w - 32.0), max(10.0, content_h - 24.0)),
                int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                empty_msg,
            )

        # Linhas-guia verticais sutis dos marcadores
        if self._markers:
            for marker in self._markers:
                if marker.time_ms < vis_start_ms - 1.0 or marker.time_ms > vis_end_ms + 1.0:
                    continue
                mx = self._ms_to_x(float(marker.time_ms))
                if mx < header_w - 1.0 or mx > float(vp_w) + 1.0:
                    continue
                guide_col = QColor(marker.color)
                guide_col.setAlpha(95)
                painter.setPen(QPen(guide_col, 1.0, Qt.PenStyle.DashLine))
                painter.drawLine(QPointF(mx, ruler_h), QPointF(mx, float(vp_h)))

        # Banda vertical translúcida do trecho [A..B] no conteúdo
        if self._range_selection is not None:
            ra, rb = self._range_selection
            rx1 = self._ms_to_x(float(ra))
            rx2 = self._ms_to_x(float(rb))
            if rx2 >= header_w and rx1 <= float(vp_w):
                band_fill = QColor(accent)
                band_fill.setAlpha(38)
                painter.fillRect(QRectF(rx1, ruler_h, max(1.0, rx2 - rx1), content_h), band_fill)
                edge_col = QColor(accent)
                edge_col.setAlpha(190)
                painter.setPen(QPen(edge_col, 1.5))
                painter.drawLine(QPointF(rx1, ruler_h), QPointF(rx1, float(vp_h)))
                painter.drawLine(QPointF(rx2, ruler_h), QPointF(rx2, float(vp_h)))

        # Caixa de seleção por laço (marquee) acima das barras
        if self._marquee_active:
            mrect = self._marquee_rect()
            mfill = QColor(accent)
            mfill.setAlpha(45)
            painter.setPen(QPen(accent, 1.2, Qt.PenStyle.DashLine))
            painter.setBrush(mfill)
            painter.drawRect(mrect)

        # Agulha vertical do playhead acima do conteúdo
        if self._playhead_ms is not None:
            px = self._ms_to_x(float(self._playhead_ms))
            if header_w - 1.0 <= px <= float(vp_w) + 1.0:
                painter.setPen(QPen(bar_live, 1.8))
                painter.drawLine(QPointF(px, ruler_h), QPointF(px, float(vp_h)))

        painter.restore()

        # Régua superior fixa
        painter.save()
        painter.fillRect(QRectF(header_w, 0.0, content_w, ruler_h), bg_surface)
        painter.setClipRect(QRectF(header_w, 0.0, content_w, ruler_h))

        # Banda do trecho [A..B] na régua
        if self._range_selection is not None:
            ra, rb = self._range_selection
            rx1 = self._ms_to_x(float(ra))
            rx2 = self._ms_to_x(float(rb))
            if rx2 >= header_w and rx1 <= float(vp_w):
                rfill = QColor(accent)
                rfill.setAlpha(58)
                painter.fillRect(QRectF(rx1, 0.0, max(1.0, rx2 - rx1), ruler_h), rfill)
                painter.setPen(QPen(accent, 1.5))
                painter.drawLine(QPointF(rx1, 0.0), QPointF(rx1, ruler_h))
                painter.drawLine(QPointF(rx2, 0.0), QPointF(rx2, ruler_h))

        painter.setFont(small_font)
        tick_ms = first_tick
        while True:
            tx = self._ms_to_x(float(tick_ms))
            if tx > float(vp_w) + 1.0:
                break
            if tx >= header_w - 1.0:
                painter.setPen(QPen(border_strong, 1.0))
                painter.drawLine(QPointF(tx, ruler_h - 8.0), QPointF(tx, ruler_h))
                painter.setPen(text_muted)
                painter.drawText(
                    QRectF(tx + 4.0, 2.0, 80.0, ruler_h - 10.0),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    _format_tick_label(tick_ms),
                )
            tick_ms += tick_step

        # Bandeiras de marcadores na régua
        if self._markers:
            mk_fm = QFontMetricsF(small_font)
            painter.setFont(small_font)
            for marker in self._markers:
                flag_rect = self._marker_flag_rect(marker)
                if flag_rect.right() < header_w - 1.0 or flag_rect.left() > float(vp_w) + 1.0:
                    continue
                mk_col = QColor(marker.color)
                painter.setPen(QPen(mk_col, 1.4))
                painter.drawLine(
                    QPointF(flag_rect.left(), flag_rect.top()),
                    QPointF(flag_rect.left(), ruler_h),
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(mk_col)
                painter.drawRoundedRect(flag_rect, 3.0, 3.0)
                painter.setPen(_contrast_text_color(mk_col))
                elided_mk = mk_fm.elidedText(
                    marker.label,
                    Qt.TextElideMode.ElideRight,
                    max(6.0, flag_rect.width() - 8.0),
                )
                painter.drawText(
                    flag_rect.adjusted(4.0, 0.0, -4.0, 0.0),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    elided_mk,
                )

        # Triângulo do playhead na régua
        if self._playhead_ms is not None:
            px = self._ms_to_x(float(self._playhead_ms))
            if header_w - 8.0 <= px <= float(vp_w) + 8.0:
                tri = QPolygonF(
                    [
                        QPointF(px - 6.0, ruler_h - 10.0),
                        QPointF(px + 6.0, ruler_h - 10.0),
                        QPointF(px, ruler_h),
                    ]
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bar_live)
                painter.drawPolygon(tri)

        painter.restore()

        # Cabeçalhos fixos à esquerda
        painter.save()
        painter.fillRect(QRectF(0.0, ruler_h, header_w, content_h), bg_surface)
        painter.setClipRect(QRectF(0.0, ruler_h, header_w, content_h))
        header_fm = QFontMetricsF(base_font)
        painter.setFont(base_font)
        for lane_idx, lane in enumerate(self._kb_lanes):
            y_top = ruler_h + lane.y_top - scroll_y
            y_bot = y_top + lane.height
            if y_bot < ruler_h or y_top > float(vp_h):
                continue
            if lane_idx % 2 == 1:
                alt_hdr = QColor(table_alt)
                alt_hdr.setAlpha(90)
                painter.fillRect(QRectF(0.0, y_top, header_w, lane.height), alt_hdr)
            painter.setPen(text_color)
            elided = header_fm.elidedText(
                lane.label,
                Qt.TextElideMode.ElideRight,
                max(10.0, header_w - 16.0),
            )
            painter.drawText(
                QRectF(10.0, y_top, header_w - 16.0, lane.height),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elided,
            )
            painter.setPen(QPen(border, 1.0))
            painter.drawLine(QPointF(0.0, y_bot), QPointF(header_w, y_bot))

        if self._wait_lane is not None:
            wy_top = ruler_h + self._wait_lane.y_top - scroll_y
            wy_bot = wy_top + self._wait_lane.height
            if wy_bot >= ruler_h and wy_top <= float(vp_h):
                if len(self._kb_lanes) % 2 == 1:
                    alt_hdr = QColor(table_alt)
                    alt_hdr.setAlpha(90)
                    painter.fillRect(
                        QRectF(0.0, wy_top, header_w, self._wait_lane.height),
                        alt_hdr,
                    )
                painter.setPen(warning)
                painter.drawText(
                    QRectF(10.0, wy_top, header_w - 16.0, self._wait_lane.height),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    self._wait_lane.label,
                )
                painter.setPen(QPen(border, 1.0))
                painter.drawLine(QPointF(0.0, wy_bot), QPointF(header_w, wy_bot))

        if self._mouse_items:
            my_top = ruler_h + self._mouse_y_top - scroll_y
            my_bot = my_top + float(self.lane_height)
            if my_bot >= ruler_h and my_top <= float(vp_h):
                painter.setPen(text_muted)
                mouse_label = _tr_or("timeline_canvas.mouse_lane", "Mouse")
                painter.drawText(
                    QRectF(10.0, my_top, header_w - 16.0, float(self.lane_height)),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    mouse_label,
                )
                painter.setPen(QPen(border, 1.0))
                painter.drawLine(QPointF(0.0, my_bot), QPointF(header_w, my_bot))
        painter.restore()

        # Canto superior esquerdo
        painter.fillRect(QRectF(0.0, 0.0, header_w, ruler_h), bg_surface)
        painter.setFont(small_font)
        painter.setPen(text_muted)
        painter.drawText(
            QRectF(10.0, 0.0, header_w - 14.0, ruler_h),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            _tr_or("timeline_canvas.header_key", "Tecla"),
        )

        # Divisórias principais da régua e do cabeçalho
        painter.setPen(QPen(border_strong, 1.0))
        painter.drawLine(QPointF(0.0, ruler_h), QPointF(float(vp_w), ruler_h))
        painter.drawLine(QPointF(header_w, 0.0), QPointF(header_w, float(vp_h)))

        painter.end()

    def _paint_keyboard_bar(
        self,
        painter: QPainter,
        entry: _BarEntry,
        fm: QFontMetricsF,
        *,
        bar_kb: QColor,
        bar_live: QColor,
        accent: QColor,
        table_sel: QColor,
        border_strong: QColor,
    ) -> None:
        rect = self._entry_rect(entry)
        item = entry.item
        is_selected = item.item_id in self._selected_set
        is_dragging = self._drag_item_id == item.item_id
        is_hovered = self._hovered_id == item.item_id

        fill = QColor(bar_live if item.is_live else bar_kb)
        if is_selected and not item.is_live:
            fill = fill.lighter(115)

        if is_selected:
            glow_rect = rect.adjusted(-1.5, -1.5, 1.5, 1.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(table_sel)
            painter.drawRoundedRect(glow_rect, 5.5, 5.5)

        pen_color = accent if (is_selected or is_dragging) else border_strong
        pen_width = 2.0 if (is_selected or is_dragging) else 1.0
        painter.setPen(QPen(pen_color, pen_width))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 4.0, 4.0)

        # Indicadores discretos nas alças laterais de resize quando ativo
        if (
            (is_selected or is_hovered)
            and rect.width() >= RESIZE_ENABLE_MIN_WIDTH
            and item.editable
            and not item.is_live
            and not self._busy
            and not self._locked
        ):
            handle_col = _contrast_text_color(fill)
            handle_col.setAlpha(155)
            painter.setPen(QPen(handle_col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            y1 = rect.top() + 5.0
            y2 = rect.bottom() - 5.0
            painter.drawLine(QPointF(rect.left() + 4.0, y1), QPointF(rect.left() + 4.0, y2))
            painter.drawLine(QPointF(rect.right() - 4.0, y1), QPointF(rect.right() - 4.0, y2))

        # Rótulo da tecla se houver espaço útil
        text_avail = rect.width() - 10.0
        if text_avail >= 14.0:
            painter.setPen(_contrast_text_color(fill))
            label = fm.elidedText(item.label, Qt.TextElideMode.ElideRight, text_avail)
            painter.drawText(
                rect.adjusted(5.0, 0.0, -5.0, 0.0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                label,
            )

    def _paint_sub_loops(
        self,
        painter: QPainter,
        *,
        small_font: QFont,
        header_w: float,
        ruler_h: float,
        vp_w: float,
        vp_h: float,
        vis_start_ms: float,
        vis_end_ms: float,
        accent: QColor,
    ) -> None:
        badge_fm = QFontMetricsF(small_font)
        content_h = max(0.0, vp_h - ruler_h)
        for block in self._sub_loops:
            if block.end_ms < vis_start_ms or block.start_ms > vis_end_ms:
                continue
            x1 = self._ms_to_x(float(block.start_ms))
            x2 = self._ms_to_x(float(block.end_ms))
            if x2 < header_w or x1 > vp_w:
                continue
            span_fill = QColor(accent)
            span_fill.setAlpha(24)
            painter.fillRect(
                QRectF(x1, ruler_h, max(1.0, x2 - x1), content_h),
                span_fill,
            )
            edge_col = QColor(accent)
            edge_col.setAlpha(125)
            painter.setPen(QPen(edge_col, 1.0, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(x1, ruler_h), QPointF(x1, vp_h))
            painter.drawLine(QPointF(x2, ruler_h), QPointF(x2, vp_h))

            badge_rect = self._sub_loop_badge_rect(block)
            badge_bg = QColor(accent)
            badge_bg.setAlpha(210)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(badge_bg)
            painter.drawRoundedRect(badge_rect, 4.0, 4.0)
            painter.setFont(small_font)
            painter.setPen(_contrast_text_color(accent))
            badge_text = badge_fm.elidedText(
                self._sub_loop_badge_text(block),
                Qt.TextElideMode.ElideRight,
                max(8.0, badge_rect.width() - 8.0),
            )
            painter.drawText(
                badge_rect.adjusted(4.0, 0.0, -4.0, 0.0),
                int(Qt.AlignmentFlag.AlignCenter),
                badge_text,
            )

    def _paint_wait_bar(
        self,
        painter: QPainter,
        entry: _BarEntry,
        fm: QFontMetricsF,
        *,
        warning: QColor,
        accent: QColor,
        table_sel: QColor,
        text_color: QColor,
    ) -> None:
        rect = self._entry_rect(entry)
        item = entry.item
        is_selected = item.item_id in self._selected_set
        is_dragging = self._drag_item_id == item.item_id
        is_hovered = self._hovered_id == item.item_id

        if is_selected:
            glow_rect = rect.adjusted(-1.5, -1.5, 1.5, 1.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(table_sel)
            painter.drawRoundedRect(glow_rect, 5.5, 5.5)

        fill = QColor(warning)
        fill.setAlpha(72 if not is_selected else 108)
        pen_color = accent if (is_selected or is_dragging) else warning
        pen_width = 2.0 if (is_selected or is_dragging) else 1.4
        painter.setPen(QPen(pen_color, pen_width, Qt.PenStyle.DashLine))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 4.0, 4.0)

        if (
            (is_selected or is_hovered)
            and rect.width() >= RESIZE_ENABLE_MIN_WIDTH
            and item.editable
            and not item.is_live
            and not self._busy
            and not self._locked
        ):
            handle_col = QColor(warning)
            handle_col.setAlpha(210)
            painter.setPen(QPen(handle_col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            y1 = rect.top() + 5.0
            y2 = rect.bottom() - 5.0
            painter.drawLine(QPointF(rect.left() + 4.0, y1), QPointF(rect.left() + 4.0, y2))
            painter.drawLine(QPointF(rect.right() - 4.0, y1), QPointF(rect.right() - 4.0, y2))

        text_avail = rect.width() - 10.0
        if text_avail >= 16.0:
            raw_label = item.label.strip() or f"{entry.duration_ms} ms"
            painter.setPen(text_color)
            label = fm.elidedText(raw_label, Qt.TextElideMode.ElideRight, text_avail)
            painter.drawText(
                rect.adjusted(5.0, 0.0, -5.0, 0.0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                label,
            )

    def _paint_mouse_lane(
        self,
        painter: QPainter,
        *,
        ruler_h: float,
        vp_h: float,
        header_w: float,
        vp_w: float,
        scroll_y: float,
        vis_start_ms: float,
        vis_end_ms: float,
        bar_mouse: QColor,
        text_muted: QColor,
        accent: QColor,
    ) -> None:
        my_top = ruler_h + self._mouse_y_top - scroll_y
        my_bot = my_top + float(self.lane_height)
        if my_bot < ruler_h or my_top > vp_h:
            return

        lo_ms = int(math.floor(vis_start_ms - 1.0))
        hi_ms = int(math.ceil(vis_end_ms + 1.0))
        lo = bisect.bisect_left(self._mouse_times, lo_ms)
        hi = bisect.bisect_right(self._mouse_times, hi_ms)

        # Decimação por pixel x priorizando down/up/wheel sobre move
        buckets: dict[int, tuple[int, TimelineItem, float]] = {}
        for idx in range(lo, hi):
            item = self._mouse_items[idx]
            ev_x = self._ms_to_x(float(self._mouse_times[idx]))
            if ev_x < header_w - 2.0 or ev_x > vp_w + 2.0:
                continue
            px_key = int(round(ev_x))
            ev_type = item.mouse_event.event_type if item.mouse_event else "move"
            prio = _MOUSE_EVENT_PRIORITY.get(ev_type, 0)
            prev = buckets.get(px_key)
            if prev is None or prio > prev[0]:
                buckets[px_key] = (prio, item, ev_x)

        cy = my_top + float(self.lane_height) * 0.5
        for prio, item, ev_x in buckets.values():
            is_selected = item.item_id in self._selected_set
            if prio == 0:
                half_h = 4.0
                pen_w = 1.2
                color = accent if is_selected else bar_mouse
            elif prio == 1:
                half_h = 7.0
                pen_w = 2.0
                color = accent if is_selected else text_muted
            else:
                half_h = 9.5
                pen_w = 2.6
                color = accent if is_selected else text_muted

            painter.setPen(QPen(color, pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(ev_x, cy - half_h), QPointF(ev_x, cy + half_h))
