"""Frameless companion surfaces. Delegates reads and history to the existing presenters."""
from datetime import date, timedelta
from math import cos, sin, radians
from PySide6.QtCore import QObject, QEvent, QTimer, QRectF, QPointF, Qt, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QLinearGradient, QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget, QToolButton, QMenu
from star_card_style import PALETTES, menu_style
from star_layout import arrange
from token_panel import TokenDialog, METRICS, LABELS, period, summarize_period_metric, format_cell_value

Q, T = 1, 2


def short(value):
    if value is None:
        return "—"
    for unit, divisor in (("B",10**9),("M",10**6),("K",1000)):
        if value >= divisor:
            return f"{value/divisor:.2f}".rstrip("0").rstrip(".") + unit
    return str(value)


class Surface(QWidget):
    def __init__(self, controller, kind):
        self.hub = controller
        self.kind = kind
        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
        if controller.pet.preferences.options.always_on_top:
            flags |= Qt.WindowStaysOnTopHint
        super().__init__(controller.pet, flags)
        self.setWindowTitle(("星穹胶囊","额度星盘","Token 统计")[kind])
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.fade = QPropertyAnimation(self, b"windowOpacity", self)
        self.fade.setDuration(180)
        self.fade.setEasingCurve(QEasingCurve.OutCubic)
        self.buttons = {}
        self.hover = None
        self.edge=False
        self.detail = False
        self.page = 0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        if not kind:
            self.hit("额度",0,0,109,54,lambda: controller.toggle(Q))
            self.hit("今日输入",109,0,90,54,lambda: controller.toggle(T))
            self.hit("全部展开或收起",199,0,37,54,controller.both)
        else:
            self.hit("刷新",273,9,34,37,lambda: controller.refresh(kind))
            self.hit("收起",309,9,36,37,lambda: controller.toggle(kind))
            if kind == Q:
                self.hit("模型组",158,54,187,36,lambda: self.choose(controller.quota.groups,"模型组"))
                self.hit("额度明细",14,52,140,135,self.show_detail)
                self.hit("重置与周期",158,92,187,90,self.show_detail)
                if controller.quota.client:
                    view = controller.quota.history_view
                    self.hit("历史范围",243,184,103,34,lambda: self.choose(view.period,"历史范围"))
                    self.hit("额度周期",13,184,175,34,lambda: self.choose(view.bucket,"额度周期"))
                self.hit("刷新状态",12,325,161,47,self.show_detail)
                self.hit("查看输入",180,325,164,47,lambda: controller.open(T))
            else:
                self.hit("星盘明细",10,8,96,116,controller.quota_page)
                self.hit("选择模型",108,7,149,39,lambda: self.choose(controller.quota.groups,"选择模型"))
                self.hit("时间范围",110,46,225,33,lambda: self.choose(controller.token.span,"时间范围"))
                for i,name in enumerate(LABELS):
                    self.hit(name,15+82*i,126,81,34,lambda i=i:controller.metric(i))
                self.hit("每日明细",216,324,133,48,self.show_detail)
                self.hit("数据来源",12,324,200,48,controller.token_details)
            self.summary_buttons = set(self.buttons)
            self.hit("返回",9,6,239,41,self.back)
            self.hit("上一页",12,325,48,44,lambda:self.turn(-1))
            self.hit("下一页",118,325,48,44,lambda:self.turn(1))
            self.hit("完整明细",190,325,157,44,controller.quota_details if kind==Q else controller.token_details)
            if kind==T:
                for i,name in enumerate(LABELS):
                    self.hit("明细"+name,15+82*i,51,81,34,lambda i=i:controller.metric(i))
            self.show_detail(False)

    def edge_mode(self,enabled):
        if self.edge==enabled:
            return
        self.edge=enabled
        for name,(button,_) in self.buttons.items():
            button.setVisible(not enabled or name=="额度")
        self.update()

    def back(self):
        if self.kind==Q:
            self.hub.open(T)
        else:
            self.show_detail(False)

    def show_detail(self,enabled=True):
        self.detail=enabled
        self.page=0
        self.hover=None
        for name,(button,_) in self.buttons.items():
            button.setVisible(name in ("刷新","收起") or (name in self.summary_buttons)!=enabled)
        self.sync_pages()
        if self.isVisible():
            self.setFocus()
        self.update()

    def detail_rows(self):
        if self.kind==Q:
            q=self.hub.quota
            return list(q.live_buckets) or ([None] if not q.client else [])
        t=self.hub.token
        return period(t.data,t.span.currentData(),date.today())[::-1] if t.data else []

    def turn(self,delta):
        self.page=max(0,min(self.page+delta,self.page_count()-1))
        self.sync_pages()
        self.update()

    def sync_pages(self):
        if not self.detail:
            return
        pages=self.page_count()
        self.page=min(self.page,pages-1)
        for name,active in (("上一页",self.page>0),("下一页",self.page+1<pages)):
            button=self.buttons[name][0]
            button.setVisible(pages>1)
            button.setEnabled(active)

    def page_count(self):
        return max(1,(len(self.detail_rows())-1)//(3 if self.kind==Q else 7)+1)

    def wheelEvent(self,event):
        if self.detail and event.angleDelta().y():
            self.turn(-1 if event.angleDelta().y()>0 else 1)
            event.accept()
        else:
            super().wheelEvent(event)

    def hit(self, label, x,y,w,h, callback):
        button = QToolButton(self)
        button.setAccessibleName(label)
        button.setToolTip(label)
        button.setStyleSheet("QToolButton{border:none;background:transparent;border-radius:9px}"
                             "QToolButton:hover{background:rgba(156,122,210,28)}"
                             "QToolButton:focus{border:1px solid #9878ce}")
        button.setFocusPolicy(Qt.StrongFocus)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda checked=False: callback())
        self.buttons[label] = button, (x,y,w,h)

    def choose(self, combo, label):
        menu = QMenu(self)
        menu.setStyleSheet(menu_style(self.hub.theme))
        for i in range(combo.count()):
            a = menu.addAction(combo.itemText(i))
            a.setCheckable(True)
            a.setChecked(combo.currentIndex()==i)
        b = self.buttons[label][0]
        selected = menu.exec(b.mapToGlobal(b.rect().bottomLeft()))
        if selected:
            combo.setCurrentIndex(menu.actions().index(selected))
            self.hub.sync()
        menu.deleteLater()

    def resizeEvent(self,event):
        self.sx = self.width()/(360 if self.kind else 236)
        self.sy = self.height()/(374 if self.kind else 54)
        if self.edge:
            self.sx=self.sy=1
            self.buttons["额度"][0].setGeometry(self.rect())
            return
        for b,box in self.buttons.values():
            x,y,w,h=box
            b.setGeometry(round(x*self.sx),round(y*self.sy),round(w*self.sx),round(h*self.sy))

    def keyPressEvent(self,event):
        if self.detail and event.key() in (Qt.Key_Escape,Qt.Key_Backspace):
            self.back()
        elif self.detail and event.key() in (Qt.Key_PageUp,Qt.Key_PageDown):
            self.turn(-1 if event.key()==Qt.Key_PageUp else 1)
        elif event.key()==Qt.Key_Escape:
            self.hub.collapse()
        else:
            super().keyPressEvent(event)

    def mouseMoveEvent(self,event):
        if self.kind==T:
            x,y=event.position().x()/self.sx,event.position().y()/self.sy
            self.hover = (x-22)/316 if 22<=x<338 and 164<=y<295 else None
            self.update()

    def leaveEvent(self,event):
        self.hover=None
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(self.sx,self.sy)
            self.draw(p)
        finally:
            p.end()

    def draw(self,p):
        hub=self.hub
        q,t=hub.quota,hub.token
        bg,soft,rule,ink,muted,violet,gold,_=PALETTES[hub.theme]
        accents = getattr(hub.pet, "costume_accent", None)
        if accents:
            violet = accents[hub.theme == "light"]
        w,h=(360,374) if self.kind else (236,54)
        def box(x,y,width,height,color,r=3):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(x,y,width,height),r,r)
        def text(x,y,width,value,size=13,color=ink,bold=False,align=Qt.AlignLeft,height=24):
            font=QFont("Microsoft YaHei UI")
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QColor(color))
            value=p.fontMetrics().elidedText(str(value),Qt.ElideRight,int(width))
            p.drawText(QRectF(x,y,width,height),align|Qt.AlignVCenter,value)
        def line(x1,y1,x2,y2,color=rule,width=1):
            p.setPen(QPen(QColor(color),width,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(QPointF(x1,y1),QPointF(x2,y2))
        def star(x,y,r,color):
            path=QPainterPath(QPointF(x,y-r))
            for dx,dy in [(r,0),(0,r),(-r,0),(0,-r)]:
                path.quadTo(x,y,x+dx,y+dy)
            p.fillPath(path,QColor(color))
        def arc(x,y,r,start,span,color,width):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(color),width,Qt.SolidLine,Qt.RoundCap))
            p.drawArc(QRectF(x-r,y-r,2*r,2*r),round(start*16),round(span*16))
        if self.edge:
            box(0,0,54,54,bg,27)
            arc(27,27,23,90,-360,rule,3)
            if hub.fraction() is not None:
                arc(27,27,23,90,-360*hub.fraction(),violet,3)
            star(27,15,6,gold)
            text(3,20,48,q.badge.text() or "—",13,ink,True,Qt.AlignCenter)
            return
        box(0,0,w,h,bg,23 if self.kind else 27)
        percent=q.badge.text() or "—"
        frac=hub.fraction()
        today=short(hub.today())
        if not self.kind:
            arc(27,27,15,90,-360,rule,3)
            if frac is not None:
                arc(27,27,15,90,-360*frac,violet,3)
            star(27,27,10,violet)
            text(51,5,58,"模拟额度" if not q.client else q.freshness_badge.text(),10,muted,height=17)
            text(51,21,57,percent,16,ink,True)
            line(109,15,109,39)
            text(123,5,80,"今日输入",10,muted,height=17)
            text(123,21,80,today,16,ink,True)
            dy=4 if hub.order else -4
            line(209,27-dy/2,215,27+dy/2,violet,2)
            line(215,27+dy/2,221,27-dy/2,violet,2)
            return
        line(22,325,338,325)
        arc(290,27,7,40,-290,muted,1.6)
        line(296,19,296,25,muted,1.6)
        line(290,25,296,25,muted,1.6)
        line(321,27,333,27,muted,1.6)
        if self.detail:
            rows=self.detail_rows()
            limit=3 if self.kind==Q else 7
            pages=max(1,(len(rows)-1)//limit+1)
            self.page=min(self.page,pages-1)
            part=rows[self.page*limit:(self.page+1)*limit]
            line(34,20,27,27,violet,2)
            line(27,27,34,34,violet,2)
            text(51,15,210,"额度明细" if self.kind==Q else "Token 每日明细",16,ink,True)
            if self.kind==Q:
                text(22,54,165,q.group or "暂无模型组",15,ink,True)
                text(188,54,150,q.freshness_badge.text(),12,muted,False,Qt.AlignRight)
                for i,b in enumerate(part):
                    y=91+i*62
                    label={"5h":"5 小时额度","weekly":"每周额度"}.get(b.window,b.window) if b else "模拟额度"
                    fraction=b.remaining_fraction if b else frac
                    text(22,y,210,label,13,ink,True)
                    text(236,y,102,f"剩余 {fraction:.0%}" if fraction is not None else "—",14,violet,True,Qt.AlignRight)
                    box(22,y+27,316,5,rule)
                    if fraction:
                        box(22,y+27,316*fraction,5,violet)
                    text(22,y+34,316,"重置  "+q.local_time(b.resets_at) if b and b.resets_at else "未提供重置时间",11,muted)
                status=q.status.text().splitlines()
                if len(status)>1:
                    text(22,278,316," · ".join(status[:-1]),11,muted)
                text(22,298,316,status[-1] if status else "",11,muted)
            else:
                key=t.metric_box.currentIndex()
                for i,label in enumerate(LABELS):
                    x=15+82*i
                    text(x,56,81,label,12,violet if i==key else muted,i==key,Qt.AlignCenter)
                    if i==key:
                        box(x+20,81,41,2,violet)
                metric=METRICS[key]
                peak=max([1]+[(v or {}).get(metric) or 0 for _,v in rows])
                for i,(day,v) in enumerate(part):
                    y=92+i*29
                    value=(v or {}).get(metric)
                    text(22,y,82,day,12,ink)
                    if value is not None:
                        box(114,y+9,88,6,rule)
                        if value:
                            box(114,y+9,max(2,88*value/peak),6,violet)
                    text(204,y,134,format_cell_value(v,metric),13,ink,True,Qt.AlignRight)
                hint=t.span.currentText()+" · 本机估算 · — 表示未观测"
                if not t.status.text().startswith("更新于"):
                    hint=t.status.text()
                text(22,296,316,hint,11,muted)
            if not rows:
                text(22,164,316,"暂无可用记录",14,muted,False,Qt.AlignCenter)
            if pages>1:
                text(12,335,48,"‹",22,violet if self.page else muted,False,Qt.AlignCenter)
                text(60,336,58,f"{self.page+1} / {pages}",12,muted,False,Qt.AlignCenter)
                text(118,335,48,"›",22,violet if self.page+1<pages else muted,False,Qt.AlignCenter)
            else:
                text(22,336,162,"按 Esc 返回概览",11,muted)
            text(191,336,147,"完整明细  ›",13,violet,False,Qt.AlignRight)
            return
        if self.kind==T:
            key=t.metric_box.currentIndex()
            arc(58,62,37,225,-270,rule,5)
            if frac is not None:
                arc(58,62,37,225,-270*frac,violet,5)
                a=radians(135+270*frac)
                star(58+37*cos(a),62+37*sin(a),8,gold)
            text(17,43,82,percent,21,ink,True,Qt.AlignCenter,32)
            text(19,72,78,"剩余额度",10,muted,False,Qt.AlignCenter)
            text(12,100,94,q.freshness_badge.text(),10,muted,False,Qt.AlignCenter)
            text(115,14,148,(q.group or "暂无模型组")+"  ›",15,ink,True)
            text(115,47,220,t.span.currentText()+" · Token "+LABELS[key]+"  ›",12,muted)
            rows=period(t.data,t.span.currentData(),date.today()) if t.data else []
            amount,count=summarize_period_metric(rows,METRICS[key])
            text(115,73,132,short(amount) if count else "—",26,ink,True,height=44)
            text(243,86,95,"今日 "+short(hub.today(key)),11,violet,False,Qt.AlignRight)
            for i,label in enumerate(LABELS):
                x=15+82*i
                text(x,130,81,label,12,violet if i==key else muted,i==key,Qt.AlignCenter)
                if i==key:
                    box(x+20,156,41,2,violet)
            if not count:
                text(22,213,316,"扫描中…" if not t.refresh.isEnabled() else "暂无可用计数",13,muted,False,Qt.AlignCenter)
            else:
                vals=[row.get(METRICS[key]) if row else None for _,row in rows]
                top=max(1,max(v for v in vals if v is not None))
                for y in (186,219,252,285):
                    line(22,y,338,y)
                step=316/len(rows)
                for i,v in enumerate(vals):
                    x=22+(i+.5)*step
                    if v is None:
                        continue
                    height=max(2,96*v/top)
                    color=QColor(violet)
                    color.setAlpha(255 if i==len(rows)-1 else 144)
                    width=min(24,step*.68)
                    box(x-width/2,285-height,width,height,color,4)
                previous=None
                for i,value in enumerate(vals):
                    window=vals[max(0,i-6):i+1]
                    if len(window)<2 or None in window:
                        previous=None
                        continue
                    pt=(22+(i+.5)*step,285-96*sum(window)/len(window)/top)
                    if previous:
                        line(*previous,*pt,gold,2)
                    if len(vals)<=31:
                        box(pt[0]-2,pt[1]-2,4,4,gold,2)
                    previous=pt
                if self.hover is None:
                    text(22,161,165,"每日用量",11,muted)
                    if len(vals)>1:
                        line(215,173,230,173,gold,2)
                        text(235,161,105,"近 7 日移动均值",11,muted)
                if self.hover is not None:
                    idx=int(self.hover*len(rows))
                    v=vals[idx]
                    text(22,161,316,rows[idx][0]+"    "+(f"{v:,}" if v is not None else "—"),12,violet,False,Qt.AlignCenter)
                text(22,292,100,rows[0][0],11,muted)
                text(235,292,103,rows[-1][0],11,muted,False,Qt.AlignRight)
            status=t.status.text()
            hint="缓存单列 · 未观测记为 —" if status.startswith("更新于") and not t.data.get("failed") else status
            text(22,337,201,hint,11,muted)
            text(224,337,113,"每日明细  ›",13,violet,False,Qt.AlignRight)
