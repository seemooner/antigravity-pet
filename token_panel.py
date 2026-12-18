"""On-demand local Antigravity usage. Only aggregates reach the UI."""
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from star_card_style import PALETTES, card_style
from token_audit import audit, METRICS

LABELS = ("输入", "输出", "缓存读取", "缓存写入")


def period(data, days, today):
    daily = data["daily"]
    if days:
        dates = [(today - timedelta(days=i)).isoformat() for i in reversed(range(days))]
    elif daily:
        start = date.fromisoformat(min(daily))
        end = date.fromisoformat(max(daily))
        dates = [(start + timedelta(days=i)).isoformat() for i in range((end-start).days+1)]
    else:
        dates = []
    return [(day, daily.get(day)) for day in dates]


class Result(QObject):
    ready = Signal(object)


class Scan(QRunnable):
    def __init__(self, folder, result):
        super().__init__()
        self.folder, self.result = folder, result

    def run(self):
        try:
            data = audit(self.folder)
        except Exception:
            data = None
        self.result.ready.emit(data)


class Trend(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(105)
        self.theme = "dark"
        self.values = []
        self.setMouseTracking(True)

    def paintEvent(self, event):
        painter = QPainter(self)
        _, _, border, _, muted, accent, *_ = PALETTES[self.theme]
        baseline = self.height()-22
        painter.setPen(QColor(muted))
        painter.fillRect(0, baseline, self.width(), 1, QColor(border))
        if self.values:
            step = self.width()/len(self.values)
            peak = max(1, max(v for _, v in self.values))
            for i, (day, value) in enumerate(self.values):
                if len(self.values) <= 7 or i in (0, len(self.values)//2, len(self.values)-1):
                    x = min(self.width()-60, max(0, round((i+.5)*step)-30))
                    painter.drawText(x, baseline+1, 60, 20, Qt.AlignCenter, day[5:].replace("-", "/"))
                if value:
                    h = max(2, round((baseline-4)*value/peak))
                    w = max(1, min(36, int(step*.72)))
                    painter.fillRect(round((i+.5)*step-w/2), baseline-h, w, h, QColor(accent))
        painter.end()

    def mouseMoveEvent(self, event):
        if self.values:
            i = min(len(self.values)-1, int(event.position().x()*len(self.values)/self.width()))
            day, value = self.values[i]
            self.setToolTip(f"{day}    {value:,}" if value else f"{day}    暂无记录")


class TokenDialog(QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.folder = Path.home()/".gemini"/"antigravity"/"conversations"
        self.data = None
        self.result = Result(self)
        self.result.ready.connect(self.loaded)
        self.setWindowTitle("Token 统计 · Antigravity 本机估算")
        self.resize(760, 570)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        bar = QHBoxLayout()
        title = QLabel("每日用量")
        title.setStyleSheet("font-size:19px; font-weight:600")
        bar.addWidget(title)
        bar.addStretch()
        self.metric_box = QComboBox()
        self.metric_box.addItems(LABELS)
        self.span = QComboBox()
        for name, days in (("今天",1), ("近 7 天",7), ("近 30 天",30), ("全部日期",0)):
            self.span.addItem(name, days)
        self.span.setCurrentIndex(1)
        self.refresh = QPushButton("刷新")
        self.refresh.setObjectName("quotaRefresh")
        for item in (self.metric_box, self.span, self.refresh):
            bar.addWidget(item)
        layout.addLayout(bar)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("quotaStatus")
        layout.addWidget(self.status)
        self.total = QLabel()
        self.total.setStyleSheet("font-size:17px; font-weight:600")
        layout.addWidget(self.total)
        self.trend = Trend()
        layout.addWidget(self.trend)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["本地日期","生成次数",*LABELS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setMinimumSectionSize(95)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)
        self.coverage = QLabel()
        self.coverage.setWordWrap(True)
        layout.addWidget(self.coverage)
        info = QLabel("仅估算本机 AG 应用，按首个关联步骤的本地日期归属。"
                      "缓存单列，— 表示未观测到。")
        info.setObjectName("quotaStatus")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.refresh.clicked.connect(self.scan)
        self.span.currentIndexChanged.connect(self.refresh_table)
        self.metric_box.currentIndexChanged.connect(self.refresh_table)

    def open_current(self):
        theme = self.trend.theme = self.pet.preferences.options.theme
        base, surface, edge, ink, muted, _, _, selected = PALETTES[theme]
        self.setStyleSheet(card_style(theme) + f"""
            QTableWidget {{background:{base};alternate-background-color:{surface};color:{ink};
                border:1px solid {edge};selection-background-color:{selected};selection-color:{ink};}}
            QTableWidget::item {{padding-right:6px;}}
            QHeaderView::section {{background:{surface};color:{muted};border:none;
                border-bottom:1px solid {edge};padding:7px 0;}}
        """)
        self.show()
        self.raise_()
        self.activateWindow()
        if self.refresh.isEnabled():
            self.scan()

    def scan(self):
        self.refresh.setEnabled(False)
        self.status.setText("正在只读扫描本机应用会话…")
        QThreadPool.globalInstance().start(Scan(self.folder, self.result))

    def loaded(self, data):
        self.refresh.setEnabled(True)
        if not data or not data["read"] or not data.get("unique"):
            self.status.setText("没有可用计数，请检查本机应用会话。" +
                                (" 已保留上次结果。" if self.data else ""))
            return
        if data["failed"] and self.data and not self.data["failed"]:
            self.status.setText(f"本次有 {data['failed']} 个库无法读取，保留上次完整扫描结果。")
            return
        self.data = data
        self.status.setText(f"更新于 {data['scanned_at'].replace('T',' ')}    "
                            f"已读取 {data['read']}/{data['files']} 个库    "
                            f"已计入 {data['unique']:,} 条生成记录")
        self.refresh_table()

    def refresh_table(self):
        data = self.data
        if not data:
            return
        rows = period(data, self.span.currentData(), date.today())
        key = METRICS[self.metric_box.currentIndex()]
        self.trend.values = [(d, r[key] if r else 0) for d, r in rows]
        self.trend.update()
        amount = sum(v for _, v in self.trend.values)
        total = f"{amount:,}" if amount else "—"
        self.total.setText(f"{self.metric_box.currentText()}    {total}   Token")
        self.table.setRowCount(len(rows))
        for row, (day, values) in enumerate(reversed(rows)):
            for col, name in enumerate((None, "count", *METRICS)):
                text = day if not name else (f"{values[name]:,}" if values and values[name] else "—")
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter if not col else Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, col, item)
        self.table.scrollToTop()
        duplicates = data.get("repeated_id",0) + data.get("copied_events",0)
        conflicts = data.get("conflicting_ids",0) + data.get("ambiguous_events",0)
        self.coverage.setText(f"全库    重复命中 {duplicates:,}    冲突组 {conflicts:,}    "
                              f"缺少可用计数 {data.get('unusable',0):,}    "
                              f"未归日 {data['undated'].get('count',0):,}（不计入日期汇总）")
