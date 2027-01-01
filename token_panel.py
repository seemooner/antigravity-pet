"""On-demand local Antigravity usage. Only aggregates reach the UI."""
import csv
import io
import json
import os
import re
from datetime import date, datetime, timedelta
from tempfile import NamedTemporaryFile
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event
from PySide6.QtCore import QTimer

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from star_card_style import PALETTES, StyledComboBox, TOKENS, card_style
from token_audit import DEFAULT_SOURCES, METRICS, audit, default_folder

LABELS = ("输入", "输出", "缓存读取", "缓存写入")


def period(data, days, today):
    daily = data["daily"]
    if days:
        dates = [(today - timedelta(days=i)).isoformat() for i in reversed(range(days))]
    elif daily:
        start = date.fromisoformat(min(daily))
        end = date.fromisoformat(max(daily))
        dates = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    else:
        dates = []
    return [(day, daily.get(day)) for day in dates]


def format_cell_value(values, name):
    """Distinguish unobserved missing entries ('—') from recorded zero ('0')."""
    if values is None or values.get(name) is None:
        return "—"
    return f"{values[name]:,}"


def summarize_period_metric(rows, key):
    """Return (sum, observed_day_count) so recorded zeros are not masked as missing."""
    amount = 0
    observed = 0
    for _, values in rows:
        if values is not None and values.get(key) is not None:
            amount += values[key]
            observed += 1
    return amount, observed


EXPORT_FIELDS = ("count", *METRICS)


def _iso(value, timestamp=False):
    if type(value) is not str or value.startswith(("=", "+", "-", "@", "\t", "\r")):
        raise ValueError("Invalid date")
    if timestamp:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                            r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?", value):
            raise ValueError("Invalid timestamp")
        datetime.fromisoformat(value)
    elif date.fromisoformat(value).isoformat() != value:
        raise ValueError("Invalid day")
    return value


def _counter(value):
    if value is None or value == "":
        return None
    if type(value) is not int or value < 0:
        raise ValueError("Invalid counter")
    return value


def snapshot_token_export(data, days, today):
    if type(today) is not date or type(days) is not int or days not in (0, 1, 7, 30):
        raise ValueError("Invalid range")
    daily = data["daily"]
    scanned = _iso(data["scanned_at"], timestamp=True)
    for day in daily:
        _iso(day)
    read = _counter(data.get("read"))
    files = _counter(data.get("files"))
    failed = _counter(data.get("failed"))
    rows = []
    for day, values in period(data, days, today):
        if values is None:
            values = {}
        if not isinstance(values, dict):
            raise ValueError("Invalid row")
        rows.append({"date": day, **{k: _counter(values.get(k)) for k in EXPORT_FIELDS}})
    totals = {}
    for key in EXPORT_FIELDS:
        observed = [row[key] for row in rows if row[key] is not None]
        totals[key] = dict(sum=sum(observed), observed_days=len(observed))
    snap = dict(exported_on=today.isoformat(), span_days=days or None,
                range=f"{days}d" if days else "all", scanned_at=scanned, rows=rows, totals=totals)
    if failed is not None:
        snap["complete"] = failed == 0
        snap["failed"] = failed
    if read is not None:
        snap["read"] = read
    if files is not None:
        snap["files"] = files
    return snap


def format_token_export(snapshot, fmt):
    if fmt == "json":
        return json.dumps(snapshot, indent=2, allow_nan=False)
    if fmt != "csv":
        raise ValueError("Unknown export format")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("date", *EXPORT_FIELDS))
    for row in snapshot["rows"]:
        writer.writerow([_iso(row["date"]), *(_counter(row[k]) for k in EXPORT_FIELDS)])
    return "\ufeff" + stream.getvalue()


def write_export_file(path, content, *, bom=False):
    path = Path(path)
    temp = None
    try:
        with NamedTemporaryFile("w", dir=path.parent, delete=False, newline="",
                                encoding="utf-8-sig" if bom else "utf-8") as out:
            temp = Path(out.name)
            out.write(content.lstrip("\ufeff") if bom else content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
        temp = None
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def format_axis_tick(value):
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}".rstrip("0").rstrip(".") + "k"
    return str(round(value))


class Result(QObject):
    ready = Signal(object)


class Scan(QRunnable):
    def __init__(self, folder, mailbox, cancelled, sequence):
        super().__init__()
        self.sequence = sequence
        self.folder, self.mailbox, self.cancelled = folder, mailbox, cancelled

    def run(self):
        if self.cancelled.is_set():
            return
        try:
            data = audit(self.folder, self.cancelled)
        except Exception:
            data = None
        # Never touch a QObject from the worker, even during application teardown.
        if not self.cancelled.is_set():
            self.mailbox.put((self.sequence, data))


class Trend(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(132)
        self.theme = "dark"
        self.values = []
        self.observed = []
        self.state_message = ""
        self.chart_mode = "both"
        self.setMouseTracking(True)
        self.setAccessibleName("Token 用量趋势图")

    def set_theme(self, theme):
        if theme in PALETTES and theme != self.theme:
            self.theme = theme
            self.update()

    def set_chart_mode(self, mode):
        if mode in ("bar", "line", "both") and mode != self.chart_mode:
            self.chart_mode = mode
            self.update()

    def _is_observed(self, index):
        if index < len(self.observed):
            return self.observed[index]
        return bool(self.values[index][1])

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        _, _, border, _, muted, accent, _, well = PALETTES[self.theme]
        painter.setPen(QPen(QColor(border), 1.0))
        painter.setBrush(QColor(well))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8.0, 8.0)

        has_observed = any(self._is_observed(i) for i in range(len(self.values)))
        if self.state_message or not self.values or not has_observed:
            msg_font = QFont("Microsoft YaHei UI")
            msg_font.setPixelSize(12)
            painter.setFont(msg_font)
            painter.setPen(QColor(muted))
            text = self.state_message or "此范围暂无实测记录 · 刷新或继续使用 Antigravity 后将自动汇总"
            painter.drawText(self.rect().adjusted(16, 0, -16, 0), Qt.AlignCenter | Qt.TextWordWrap, text)
            painter.end()
            return

        left = 48.0
        right = float(self.width() - 16)
        top = 14.0
        bottom = float(self.height() - 28)
        plot_w = max(1.0, right - left)
        plot_h = max(1.0, bottom - top)
        peak = max(1, max(v for _, v in self.values))

        axis_font = QFont("Segoe UI")
        axis_font.setPixelSize(11)
        painter.setFont(axis_font)
        for ratio in (0.0, 0.5, 1.0):
            y = bottom - ratio * plot_h
            painter.setPen(QPen(QColor(border), 1.0))
            painter.drawLine(int(left), round(y), int(right), round(y))
            painter.setPen(QColor(muted))
            tick = format_axis_tick(peak * ratio) if ratio else "0"
            painter.drawText(QRectF(4, y - 8, left - 10, 16), Qt.AlignRight | Qt.AlignVCenter, tick)

        count = len(self.values)
        step = plot_w / count
        bar_w = max(2.0, min(32.0, step * 0.62))
        label_indices = (
            set(range(count)) if count <= 7
            else {0, count // 2, count - 1}
        )
        bar_fill = QColor(accent)
        if self.chart_mode == "both":
            bar_fill.setAlpha(92 if self.theme == "dark" else 72)

        line_points = []
        for i, (day, value) in enumerate(self.values):
            cx = left + (i + 0.5) * step
            if i in label_indices:
                painter.setPen(QColor(muted))
                lx = min(self.width() - 48.0, max(left - 12.0, cx - 24.0))
                painter.drawText(QRectF(lx, bottom + 5, 48, 18), Qt.AlignCenter,
                                 day[5:].replace("-", "/"))
            observed = self._is_observed(i)
            if self.chart_mode in ("bar", "both"):
                if value > 0:
                    h = max(3.0, plot_h * value / peak)
                    x = cx - bar_w / 2.0
                    y = bottom - h
                    radius = min(4.0, bar_w / 2.0, h / 2.0)
                    path = QPainterPath()
                    path.moveTo(x, bottom)
                    path.lineTo(x, y + radius)
                    path.quadTo(x, y, x + radius, y)
                    path.lineTo(x + bar_w - radius, y)
                    path.quadTo(x + bar_w, y, x + bar_w, y + radius)
                    path.lineTo(x + bar_w, bottom)
                    path.closeSubpath()
                    painter.fillPath(path, bar_fill)
                elif observed and self.chart_mode == "bar":
                    # Recorded zero renders a clear baseline notch, distinct from unobserved empty slots.
                    notch_w = max(6.0, min(20.0, bar_w * 0.78))
                    painter.fillRect(QRectF(cx - notch_w / 2.0, bottom - 3.0, notch_w, 3.0), QColor(muted))
            if self.chart_mode in ("line", "both"):
                if observed:
                    py = bottom - (plot_h * value / peak if value > 0 else 0.0)
                    line_points.append(QPointF(cx, py))
                else:
                    line_points.append(None)

        if self.chart_mode in ("line", "both") and line_points:
            # Break line segments cleanly across unobserved missing days.
            painter.setPen(QPen(QColor(accent), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            previous = None
            for pt in line_points:
                if pt is not None and previous is not None:
                    painter.drawLine(previous, pt)
                previous = pt
            # Crisp point markers with subtle well-colored halo (including observed zeros on baseline).
            painter.setPen(QPen(QColor(well), 1.2))
            painter.setBrush(QColor(accent))
            for pt in line_points:
                if pt is not None:
                    painter.drawEllipse(pt, 3.3, 3.3)

        painter.end()

    def mouseMoveEvent(self, event):
        if not self.values or self.state_message:
            self.setToolTip("")
            return
        left = 48.0
        plot_w = max(1.0, self.width() - 16 - left)
        pos_x = event.position().x()
        if pos_x < left or pos_x > self.width() - 16:
            self.setToolTip("")
            return
        i = min(len(self.values) - 1, max(0, int((pos_x - left) * len(self.values) / plot_w)))
        day, value = self.values[i]
        if self._is_observed(i):
            self.setToolTip(f"{day}    {value:,} Token")
        else:
            self.setToolTip(f"{day}    未观测到")


class _TokenItemDelegate(QStyledItemDelegate):
    """Ensure muted '—' foreground survives Qt stylesheet table styling."""

    def __init__(self, parent):
        super().__init__(parent)
        self.theme = "dark"

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        _, _, _, ink, muted, *_ = PALETTES[self.theme]
        color = QColor(muted if index.data(Qt.DisplayRole) == "—" else ink)
        option.palette.setColor(QPalette.Text, color)
        option.palette.setColor(QPalette.HighlightedText, color)


class TokenDialog(QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self._source = DEFAULT_SOURCES
        self.data = None
        self._theme = pet.preferences.options.theme if pet.preferences else "dark"
        self.result = Result(self)
        self.mailbox = SimpleQueue()
        self._sequence = 0
        self.cancelled = Event()
        self._scan_cancel = None
        self.destroyed.connect(self._cancel_all)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.collect_scan)
        self.result.ready.connect(self.loaded)
        self.setWindowTitle("Token 统计 · Antigravity 本机估算")
        self.setFocusPolicy(Qt.ClickFocus)
        self.resize(780, 672)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        title_box = QVBoxLayout()
        title_box.setSpacing(4)
        title = QLabel("Token 统计")
        title.setObjectName("dialogTitle")
        subtitle = QLabel("本机 Antigravity 应用估算")
        subtitle.setObjectName("dialogSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)

        self.metric_box = StyledComboBox()
        self.metric_box.setAccessibleName("统计指标")
        self.metric_box.addItems(LABELS)
        self.span = StyledComboBox()
        self.span.setAccessibleName("统计时间范围")
        for name, days in (("今天", 1), ("近 7 天", 7), ("近 30 天", 30), ("全部日期", 0)):
            self.span.addItem(name, days)
        self.span.setCurrentIndex(1)
        self.refresh = QPushButton("刷新")
        self.refresh.setObjectName("quotaRefresh")
        self.export_btn = QPushButton("导出…")
        self.export_btn.clicked.connect(self.export)
        self._update_export_state()
        self._view_revision = 0
        for item in (self.metric_box, self.span, self.refresh, self.export_btn):
            header.addWidget(item)
        layout.addLayout(header)

        summary_card = QFrame()
        summary_card.setObjectName("infoCard")
        card_layout = QVBoxLayout(summary_card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(8)
        caption_row = QHBoxLayout()
        caption_row.setSpacing(6)
        self.kpi_label = QLabel("近 7 天 · 输入 · 本机估算")
        self.kpi_label.setObjectName("hintLabel")
        unit_label = QLabel("单位：Token")
        unit_label.setObjectName("hintLabel")
        caption_row.addWidget(self.kpi_label)
        caption_row.addStretch(1)
        caption_row.addWidget(unit_label)
        caption_row.addSpacing(6)
        self.chart_modes = {}
        self._chart_mode_group = QButtonGroup(self)
        self._chart_mode_group.setExclusive(True)
        for mode, label in (("both", "叠加"), ("line", "折线"), ("bar", "柱状")):
            btn = QPushButton(label)
            btn.setObjectName("chartModeBtn")
            btn.setCheckable(True)
            btn.setAutoDefault(False)
            btn.setChecked(mode == "both")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, m=mode: self.trend.set_chart_mode(m))
            self._chart_mode_group.addButton(btn)
            self.chart_modes[mode] = btn
            caption_row.addWidget(btn)
        self.total = QLabel("—")
        self.total.setObjectName("kpiFigure")
        self.trend = Trend()
        card_layout.addLayout(caption_row)
        card_layout.addWidget(self.total)
        card_layout.addWidget(self.trend)
        layout.addWidget(summary_card)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["本地日期", "生成次数", *LABELS])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.horizontalHeaderItem(0).setTextAlignment(Qt.AlignCenter)
        for col in range(1, 6):
            self.table.horizontalHeaderItem(col).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setMinimumSectionSize(96)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(248)
        self._delegate = _TokenItemDelegate(self.table)
        self.table.setItemDelegate(self._delegate)
        self.table_empty = QLabel("暂无日期明细", self.table.viewport())
        self.table_empty.setObjectName("hintLabel")
        self.table_empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.table, 1)

        meta = QVBoxLayout()
        meta.setSpacing(4)
        self.status = QLabel("尚未扫描本机会话。")
        self.status.setWordWrap(True)
        self.status.setObjectName("quotaStatus")
        self.completeness = QLabel("来源：默认多源（独立版 + Orca） · 尚未扫描")
        self.completeness.setWordWrap(True)
        self.completeness.setObjectName("hintLabel")
        self.coverage = QLabel()
        self.coverage.setObjectName("hintLabel")
        self.coverage.setWordWrap(True)
        info = QLabel("按首个关联步骤的本地日期统计，缓存单列。— 表示未观测到，0 表示已记录为零。")
        info.setObjectName("hintLabel")
        info.setWordWrap(True)
        meta.addWidget(self.status)
        meta.addWidget(self.completeness)
        meta.addWidget(self.coverage)
        meta.addWidget(info)
        layout.addLayout(meta)

        self.refresh.clicked.connect(self.scan)
        self.span.currentIndexChanged.connect(self.refresh_table)
        self.metric_box.currentIndexChanged.connect(self.refresh_table)
        self._apply_theme(self._theme)

    def _apply_theme(self, theme):
        self._theme = theme
        self.setStyleSheet(card_style(theme))
        self.metric_box.set_theme(theme)
        self.span.set_theme(theme)
        self.trend.set_theme(theme)
        self._delegate.theme = theme
        self.table.viewport().update()

    def _sync_empty_overlay(self):
        self.table_empty.setGeometry(self.table.viewport().rect())
        self.table_empty.setVisible(self.table.rowCount() == 0)

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_empty_overlay()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_empty_overlay()

    def open_current(self):
        theme = self.pet.preferences.options.theme
        self._apply_theme(theme)
        if self.data:
            self.refresh_table()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self._sync_empty_overlay()
        if self.refresh.isEnabled():
            self.scan()

    def _update_export_state(self):
        enabled = (self.data and self.data.get("daily") and self.refresh.isEnabled()
                   and not self.cancelled.is_set())
        self.export_btn.setEnabled(bool(enabled))

    def hideEvent(self, event):
        self._view_revision += 1
        super().hideEvent(event)

    def export(self):
        if not self.export_btn.isEnabled() or not self.isVisible():
            return
        seq, revision = self._sequence, self._view_revision
        try:
            snapshot = snapshot_token_export(self.data, self.span.currentData(), self._rendered_day)
            name = f"antigravity-tokens-{snapshot['range']}-{snapshot['exported_on']}.csv"
            filename, chosen = QFileDialog.getSaveFileName(
                self, "导出统计", name, "CSV (*.csv);;JSON (*.json)")
            if (not filename or self.cancelled.is_set() or seq != self._sequence
                    or revision != self._view_revision or not self.isVisible()
                    or not self.export_btn.isEnabled()):
                return
            path = Path(filename)
            fmt = "json" if chosen == "JSON (*.json)" else "csv"
            if not path.suffix:
                path = path.with_suffix("." + fmt)
                if path.exists():
                    self.status.setText("文件已存在，请选择完整文件名确认覆盖。")
                    return
            elif path.suffix.lower() != "." + fmt:
                self.status.setText("文件扩展名与所选格式不一致，请重新选择。")
                return
            write_export_file(path, format_token_export(snapshot, fmt), bom=fmt == "csv")
            if self.data.get("failed"):
                self.status.setText(f"已导出 {fmt.upper()} 统计（部分结果，含 {self.data['failed']} 个失败项）。")
            else:
                self.status.setText(f"已导出 {fmt.upper()} 统计。")
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            self.status.setText("导出失败，请检查统计数据和保存位置。")

    def _source_label(self):
        return "默认多源（独立版 + Orca）" if self._source is DEFAULT_SOURCES else "指定单目录"

    def _cancel_active_scan(self):
        if self._scan_cancel is not None:
            self._scan_cancel.set()

    def _cancel_all(self):
        self.cancelled.set()
        self._cancel_active_scan()

    @property
    def folder(self):
        return default_folder() if self._source is DEFAULT_SOURCES else self._source

    @folder.setter
    def folder(self, value):
        self._cancel_active_scan()
        self._scan_cancel = None
        self._source = Path(value)
        self._sequence += 1
        self.poll.stop()
        self.refresh.setEnabled(not self.cancelled.is_set())
        self.data = None
        self._view_revision += 1
        self.total.setText("—")
        self.table.setRowCount(0)
        self.trend.values = []
        self.trend.observed = []
        self.trend.state_message = "尚未扫描当前目录"
        self.trend.update()
        self.status.setText(self.trend.state_message)
        self.completeness.setText(f"来源：{self._source_label()} · 尚未扫描")
        self.coverage.clear()
        self._sync_empty_overlay()
        self._update_export_state()

    def scan(self):
        if self.cancelled.is_set() or self.poll.isActive():
            return
        self._cancel_active_scan()
        self.refresh.setEnabled(False)
        self._update_export_state()
        self.status.setText("正在只读扫描本机应用会话…")
        if not self.data:
            self.trend.state_message = "正在只读扫描本机应用会话…"
            self.trend.update()
        self._sequence += 1
        scan_cancel = Event()
        self._scan_cancel = scan_cancel
        self.poll.start(80)
        QThreadPool.globalInstance().start(Scan(self._source, self.mailbox, scan_cancel, self._sequence))

    def collect_scan(self):
        while self.poll.isActive() and not self.cancelled.is_set():
            try:
                sequence, data = self.mailbox.get_nowait()
            except Empty:
                return
            if sequence == self._sequence:
                self.poll.stop()
                self.result.ready.emit(data)
                return

    def shutdown(self):
        self._cancel_all()
        self._update_export_state()
        self.poll.stop()

    def loaded(self, data):
        self.refresh.setEnabled(True)
        self._update_export_state()
        source_label = self._source_label()
        if data and data["failed"] and self.data and not self.data["failed"]:
            stamp = self.data["scanned_at"].replace("T", " ")
            self.status.setText(f"更新于 {stamp} · 本次有 {data['failed']} 个库无法读取，暂保留上次完整结果")
            self.completeness.setText(
                f"来源：{source_label} · 完整度：已保留上次完整结果（上次 {self.data['read']}/{self.data['files']}，"
                f"本次 {data['failed']} 个失败）"
            )
            return
        if not data or not data["read"] or not data.get("unique"):
            suffix = "，已保留上次结果" if self.data else ""
            if data and data["failed"]:
                suffix += f" · {data['failed']} 个库或来源无法读取"
            self.status.setText("没有可用计数，请确认本机应用会话目录" + suffix)
            if not self.data:
                self.total.setText("—")
                self.trend.values = []
                self.trend.observed = []
                self.trend.state_message = "暂无可用计数，请确认会话目录后点击刷新"
                self.trend.update()
                self.completeness.setText(
                    f"来源：{source_label} · 完整度：无可用数据"
                    + (f"（{data['failed']} 个库或来源无法读取）" if data and data["failed"] else "")
                )
            elif data and data["failed"]:
                self.completeness.setText(
                    f"来源：{source_label} · 完整度：暂保留上次结果（本次 {data['failed']} 个库或来源无法读取）"
                )
            self._sync_empty_overlay()
            return
        self.data = data
        self._update_export_state()
        self.trend.state_message = ""
        self.status.setText(
            f"更新于 {data['scanned_at'].replace('T', ' ')}    "
            f"已读取 {data['read']}/{data['files']} 个库    "
            f"已计入 {data['unique']:,} 条生成记录"
            + (f" · 部分结果，{data['failed']} 个库或来源无法读取" if data["failed"] else "")
        )
        if data["failed"]:
            self.completeness.setText(
                f"来源：{source_label} · 完整度：部分结果（已读 {data['read']}/{data['files']}，"
                f"{data['failed']} 个库或来源无法读取）"
            )
        else:
            self.completeness.setText(
                f"来源：{source_label} · 完整度：完整（已读 {data['read']}/{data['files']} 个库）"
            )
        self.refresh_table()

    def refresh_table(self):
        data = self.data
        if not data:
            return
        _, _, _, ink, muted, *_ = PALETTES[self._theme]
        self._view_revision += 1
        self._rendered_day = date.today()
        rows = period(data, self.span.currentData(), self._rendered_day)
        key = METRICS[self.metric_box.currentIndex()]
        metric_name = self.metric_box.currentText()
        span_name = self.span.currentText()

        self.kpi_label.setText(f"{span_name} · {metric_name} · 本机估算")
        self.trend.state_message = ""
        self.trend.values = [(d, r[key] if r and r.get(key) is not None else 0) for d, r in rows]
        self.trend.observed = [r is not None and r.get(key) is not None for _, r in rows]
        self.trend.update()

        amount, observed_count = summarize_period_metric(rows, key)
        self.total.setText(f"{amount:,} Token" if observed_count > 0 else "—")

        num_font = QFont("Segoe UI")
        num_font.setPixelSize(13)
        self.table.setRowCount(len(rows))
        for row_idx, (day, values) in enumerate(reversed(rows)):
            for col_idx, name in enumerate((None, "count", *METRICS)):
                text = day if not name else format_cell_value(values, name)
                item = QTableWidgetItem(text)
                item.setFont(num_font)
                item.setTextAlignment(
                    Qt.AlignCenter if not col_idx else Qt.AlignRight | Qt.AlignVCenter
                )
                item.setForeground(QColor(muted if text == "—" else ink))
                self.table.setItem(row_idx, col_idx, item)
        self.table.scrollToTop()
        self._sync_empty_overlay()

        duplicates = data.get("repeated_id", 0) + data.get("copied_events", 0)
        conflicts = data.get("conflicting_ids", 0) + data.get("ambiguous_events", 0)
        self.coverage.setText(
            f"全库    重复命中 {duplicates:,}    冲突组 {conflicts:,}    "
            f"缺少可用计数 {data.get('unusable', 0):,}    "
            f"未归日 {data['undated'].get('count', 0):,}（不计入日期汇总）"
        )
