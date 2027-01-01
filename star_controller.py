"""Position and lifecycle of the P1/P2 surfaces."""
from datetime import datetime, time, date, timedelta
from PySide6.QtCore import QRect, QObject, QEvent, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication
from star_panels import Surface, Q, T, TokenDialog, METRICS
from star_layout import arrange


def dock_ring(area, pet, side):
    x = area.left() + 3 if side == "left" else area.right() - 56
    inside = pet.right() + 9 if side == "left" else pet.left() - 62
    y = max(area.top(), min(pet.center().y() - 27, area.bottom() - 53))
    for left, top in ((x, pet.bottom() + 9), (x, pet.top() - 62), (inside, y)):
        rect = QRect(left, top, 54, 54)
        if area.contains(rect) and not rect.intersects(pet):
            return {0: rect}
    return {}


class StarController(QObject):
    def __init__(self, pet, demo=False):
        super().__init__(pet)
        self.pet = pet
        self.demo = demo
        self.quota = pet.quota_ui
        self.token = TokenDialog(pet)
        pet.controls.tokens = self.token
        self.order = []
        self.theme = pet.preferences.options.theme
        self.windows = {k: Surface(self,k) for k in (0,Q,T)}
        self.edge_button=self.windows[0].buttons["额度"][0]
        self.edge_button.installEventFilter(self)
        self.edge_press=None
        self.edge_hover = False
        self.pending = QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.timeout.connect(self.place)
        self.screen = None
        if QGuiApplication.instance() is not None:
            QGuiApplication.instance().screenAdded.connect(self.place)
        self.token.result.ready.connect(self.sync)
        if self.quota.client:
            self.quota.client.changed.connect(self.sync)
            self.quota.history_view.period.currentIndexChanged.connect(self.sync)
            self.quota.history_view.bucket.currentIndexChanged.connect(self.sync)
        for combo in (self.token.span,self.token.metric_box,self.quota.groups):
            combo.currentIndexChanged.connect(self.sync)
        self.pet.installEventFilter(self)
        self.quota.badge.installEventFilter(self)
        self.quota.detail.installEventFilter(self)
        self.token.installEventFilter(self)
        self.sync()
        # StarController is attached to the pet only after this constructor returns.
        focus = getattr(pet.controls, "focus_session", None)
        if getattr(focus, "capsule", None):
            focus.capsule.queue()
        if demo:
            self.token.refresh.clicked.disconnect(self.token.scan)
            self.token.refresh.clicked.connect(self.populate_demo)
            self.populate_demo()
        else:
            QTimer.singleShot(1600, self, self.scan)
        self.periodic = QTimer(self)
        self.periodic.setInterval(900000)
        self.periodic.timeout.connect(self.scan)
        if not demo:
            self.periodic.start()

    def populate_demo(self):
        values = ([63000,95000,71000,135000,91000,167000,128000],
                  [13000,17000,12000,32000,21000,43000,25000],
                  [122000,185000,93000,265000,181000,328000,311000],
                  [19000,22000,14000,43000,22000,48000,32000])
        daily = {(date.today()-timedelta(days=6-i)).isoformat():
                 dict(zip(METRICS,[row[i] for row in values]),count=4) for i in range(7)}
        self.token.loaded(dict(read=1,files=1,failed=0,unique=28,scanned_at=datetime.now().isoformat(timespec="seconds"),
                               daily=daily,undated={}))
        self.token.status.setText("模拟数据 · 未读取本机会话")
        self.sync()

    def scan(self):
        if self.demo:
            return
        if not self.pet.closing and self.pet.isVisible() and self.token.refresh.isEnabled():
            self.token.scan()
            self.sync()

    def today(self,index=0):
        return (self.token.data or {}).get("daily",{}).get(date.today().isoformat(),{}).get(METRICS[index])

    def fraction(self):
        if self.quota.main_bucket:
            return self.quota.main_bucket.remaining_fraction
        value=self.quota.badge.text()
        return int(value[:-1])/100 if value.endswith("%") and value[:-1].isdigit() else None

    def series(self,view):
        if not view:
            return [[(22,235),(52,248),(78,265)],[(99,230),(136,247),(168,273)],
                    [(187,229),(221,246),(259,274)],[(282,226),(314,238),(336,242)]] if self.demo else []
        data=view.plot.view
        if not data or not data.segments or not data.days or view.plot.error_text:
            return []
        zone=data.segments[0].points[0].captured_at.tzinfo
        start=datetime.combine(data.days[0].day,time.min,tzinfo=zone).timestamp()
        end=datetime.combine(data.days[-1].day+timedelta(days=1),time.min,tzinfo=zone).timestamp()
        return [[(22+316*(point.captured_at.timestamp()-start)/(end-start),288-66*point.remaining_fraction)
                 for point in segment.points] for segment in data.segments]

    def refresh(self,kind):
        if self.demo:
            self.populate_demo()
        elif kind==T:
            self.scan()
            self.quota.refresh.click()
        else:
            self.quota.refresh.click()
        self.sync()

    def metric(self,i):
        self.token.metric_box.setCurrentIndex(i)

    def sync(self,*_):
        if self.pet.closing:
            return
        self.theme=self.pet.preferences.options.theme
        self.windows[0].buttons["额度"][0].setToolTip(self.quota.badge.toolTip())
        self.windows[0].buttons["今日输入"][0].setToolTip(self.token.status.text())
        self.windows[Q].buttons["刷新状态"][0].setToolTip(self.quota.status.text())
        self.windows[Q].buttons["额度明细"][0].setToolTip(self.quota.reading.text())
        self.windows[T].buttons["数据来源"][0].setToolTip(self.token.status.text()+"\n"+self.token.coverage.text())
        for win in self.windows.values():
            win.sync_pages()
            win.update()

    def quota_page(self):
        self.order=[Q]
        self.windows[Q].show_detail()
        self.place()
        self.windows[Q].activateWindow()
        self.windows[Q].setFocus()

    def quota_details(self):
        self.collapse()
        self.quota.open_details()

    def token_details(self):
        self.collapse()
        self.token._apply_theme(self.theme)
        self.token.show()
        self.token.raise_()
        self.token.activateWindow()

    def collapse(self):
        self.order.clear()
        self.place()

    def toggle(self,k):
        if self.order:
            self.order.clear()
            self.place()
        else:
            self.open(k)

    def both(self):
        if self.order:
            self.collapse()
        else:
            self.order=[]
            self.open(Q)

    def open(self,k):
        if self.pet.dock:
            self.pet.clear_dock()
            self.pet.update()
        k=T
        self.windows[T].show_detail(False)
        self.order=[T]
        if not self.pet.isVisible():
            self.pet.controls.reveal()
        if k==T and not self.demo and not self.token.data:
            self.scan()
        self.place()
        win=self.windows[k]
        if win.isVisible():
            win.raise_()
            win.activateWindow()
            win.setFocus()
        elif k==T:
            self.token_details()
        else:
            self.quota_details()

    def eventFilter(self,obj,event):
        kind=event.type()
        if self.pet.closing:
            return False
        if obj==self.edge_button and self.pet.dock:
            if kind in (QEvent.Enter, QEvent.Leave, QEvent.Hide):
                self.edge_hover = kind == QEvent.Enter
                self.pet.wake()
            if kind==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
                self.edge_press=event.globalPosition().toPoint()
            elif kind==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton and self.edge_press is not None:
                pos=event.globalPosition().toPoint()
                distance=(pos-self.edge_press).manhattanLength()
                self.edge_press=None
                if distance>=QApplication.startDragDistance():
                    obj.setDown(False)
                    p=self.pet
                    target=QGuiApplication.screenAt(pos) or p.screen() or QGuiApplication.primaryScreen()
                    if target is None:
                        return True
                    area=target.availableGeometry()
                    p.clear_dock(remember=False)
                    p.move(max(area.left(),min(area.right()-p.width()+1,pos.x()-p.width()//2)),
                           max(area.top(),min(area.bottom()-p.height()+1,pos.y()-p.height()//2)))
                    p.remember_position()
                    p.update()
                    self.place()
                    return True
        if kind==QEvent.KeyPress and obj==self.pet and event.key()==Qt.Key_Escape and self.order:
            self.collapse()
            return True
        if kind in (QEvent.Hide,QEvent.Show,QEvent.Move,QEvent.Resize,QEvent.ScreenChangeInternal,
                    QEvent.WindowStateChange,QEvent.DevicePixelRatioChange):
            if obj==self.pet and kind==QEvent.Hide:
                self.order.clear()
                for win in self.windows.values():
                    win.hide()
            if not self.pending.isActive():
                self.pending.start(0)
        return False

    def place(self,*_):
        p=self.pet
        if p.closing or not p.isVisible() or p.isMinimized():
            for win in self.windows.values():
                win.hide()
            return
        screen=p.dock_screen or QGuiApplication.screenAt(p.frameGeometry().center()) or p.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            if self.screen:
                try:
                    self.screen.availableGeometryChanged.disconnect(self.place)
                except RuntimeError:
                    pass
                self.screen=None
            for win in self.windows.values():
                win.hide()
            return
        if screen!=self.screen:
            if self.screen:
                try:
                    self.screen.availableGeometryChanged.disconnect(self.place)
                except RuntimeError:
                    pass
            self.screen=screen
            screen.availableGeometryChanged.connect(self.place)
        area=getattr(self,"area_override",None) or screen.availableGeometry()
        pet=p.frameGeometry().intersected(area)
        if p.dock:
            self.order.clear()
            geometry = dock_ring(area, pet, p.dock.side)
        else:
            geometry=arrange(area,pet,self.order)
        if not p.preferences.options.show_capsule:
            geometry.pop(0,None)
        if not p.dock or 0 not in geometry:
            if p.dock and self.edge_hover:
                p.wake()
            self.edge_hover = False
            self.edge_press = None
        self.windows[0].edge_mode(bool(p.dock))
        self.order=[k for k in self.order if k in geometry]
        for k,win in self.windows.items():
            if k not in geometry:
                if win.detail:
                    win.show_detail(False)
                win.hide()
                continue
            if win.geometry()!=geometry[k]:
                win.setGeometry(geometry[k])
            if not win.isVisible():
                win.show()
                if k:
                    win.fade.stop()
                    win.fade.setStartValue(.25)
                    win.fade.setEndValue(1.)
                    win.fade.start()
        self.sync()

    def close(self):
        self.pending.stop()
        self.periodic.stop()
        if QGuiApplication.instance() is not None:
            try:
                QGuiApplication.instance().screenAdded.disconnect(self.place)
            except (RuntimeError, TypeError):
                pass
        if self.screen:
            try:
                self.screen.availableGeometryChanged.disconnect(self.place)
            except RuntimeError:
                pass
            self.screen = None
        for win in self.windows.values():
            win.hide()
