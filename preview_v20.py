"""Interactive V2.0 prototype. No tray, preference writes, live account or global input."""
from math import sin,pi
from time import perf_counter
from PySide6.QtCore import Qt,QTimer,QPointF,QRectF
from PySide6.QtGui import QFontDatabase,QPainter,QColor,QPen,QFont,QRadialGradient
from PySide6.QtWidgets import (QApplication,QWidget,QVBoxLayout,QHBoxLayout,
                               QPushButton,QComboBox,QCheckBox,QLabel)
from preview_model import Life,BASE,COSTUMES,LABELS,sample

ACTIONS={"挥手":"wave_both","伸懒腰再揉眼":"stretch_rub","喝饮料":"drink",
         "害羞":"shy","摸头":"pat","看尾巴":"tail_glance","打哈欠":"yawn"}
MOODS={"wave_both":"joy","shy":"shy","pat":"joy","drink":"relieved",
       "stretch_rub":"sleepy","yawn":"sleepy","tail_glance":"curious"}


class Scene(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(780,424)
        self.setMouseTracking(True)
        self.life=Life()
        self.key="rainbow"
        self.size_px=320
        self.auto=True
        self.name="idle"
        self.pending=None
        self.start=0.
        self.last_event=0.
        self.next=5.
        self.index=0
        self.pointer=None
        self.offset=QPointF()
        self.speed=QPointF()
        self.hit=None
        self.drag_v=0.
        self.last=perf_counter()
        self.timer=QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

    def play(self,name):
        if self.life.held:
            return
        if self.name!="idle":
            self.pending=name
            return
        self.start=self.life.clock
        self.life.interrupted=False
        self.name=name
        self.life.respond(MOODS.get(name,"calm"))
        self.next=self.start+BASE.tracks[name].ends[-1]/1000+5

    def tick(self):
        now=perf_counter()
        dt=min(.06,now-self.last)
        self.last=now
        self.advance(dt)
        self.update()

    def advance(self,dt):
        self.life.advance(dt,self.pointer,self.drag_v)
        self.drag_v*=max(0,1-dt*9)
        if not self.life.held:
            # Return to the stage with a damped spring, independent of the arm solver.
            for _ in range(6):
                self.speed+=(-self.offset*195-self.speed*21)*(dt/6)
                self.offset+=self.speed*(dt/6)
        elapsed=self.life.clock-self.start
        released=self.key!="original" and self.life.release_mix>=1.
        if self.name!="idle" and (released or elapsed>=BASE.tracks[self.name].ends[-1]/1000):
            self.name="idle"
            self.life.interrupted=False
            self.start=self.life.clock
            if self.pending:
                queued,self.pending=self.pending,None
                self.play(queued)
        if self.auto and not self.life.held and self.life.clock>=self.next:
            sequence=("tail_glance","wave_both","shy","drink","yawn","pat")
            if self.life.clock-self.last_event>35 and self.index%2==1:
                self.play("yawn" if self.index%4==1 else "stretch_rub")
            elif self.life.clock-self.last_event<2 and self.index%2==1:
                self.play("wave_both")
            else:
                self.play(sequence[self.index%len(sequence)])
            self.index+=1

    def center(self):
        return QPointF(self.width()*.75,self.height()*.48)

    def mouseMoveEvent(self,event):
        self.last_event=self.life.clock
        pos=event.position()
        d=pos-self.center()-self.offset
        self.pointer=(d.x(),d.y()+50)
        if self.life.held:
            dest=pos-self.hit-self.center()
            self.drag_v=(dest.x()-self.offset.x())/max(.008,perf_counter()-self.mouse_time)
            self.mouse_time=perf_counter()
            margin=self.size_px/2
            anchor=self.center()
            self.offset=QPointF(max(-self.width()*.48,min(self.width()-anchor.x()-margin,dest.x())),
                                 max(margin+22-anchor.y(),min(self.height()-anchor.y()-margin-29,dest.y())))
        self.update()

    def leaveEvent(self,event):
        self.pointer=None

    def mousePressEvent(self,event):
        delta=event.position()-self.center()-self.offset
        if not self.life.held and event.button()==Qt.LeftButton and abs(delta.x())<self.size_px*.31 and abs(delta.y())<self.size_px*.43:
            self.hit=delta
            self.mouse_time=perf_counter()
            # Keep the active clip clock. The original finishes its raster track;
            # the articulated styles release their joint targets into the held pose.
            self.pending=None
            self.life.grab(self.name!="idle")
            self.speed=QPointF()

    def mouseReleaseEvent(self,event):
        if self.life.held and event.button()==Qt.LeftButton:
            self.life.drop()
            self.hit=None
            self.next=max(self.life.clock,self.start+BASE.tracks[self.name].ends[-1]/1000)+5.
            self.drag_v=0.

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
            p.fillRect(self.rect(),QColor("#161524"))
            w=self.width()/2
            h=self.height()
            p.setPen(QPen(QColor("#393449"),1))
            p.drawLine(QPointF(w,20),QPointF(w,h-20))
            phase=((self.life.clock-self.start)*1000/BASE.tracks[self.name].ends[-1])%1
            for j,state in enumerate((None,self.life)):
                center=QPointF((j+.5)*w,h*.48)
                glow=QRadialGradient(center,w*.55)
                glow.setColorAt(0,QColor("#342840" if not j else "#393260"))
                glow.setColorAt(1,QColor("#161524"))
                p.fillRect(QRectF(j*w+1,0,w-2,h),glow)
                p.setPen(QColor("#beb7d0" if not j else "#c7b3ff"))
                p.drawText(QRectF(j*w,10,w,25),Qt.AlignCenter,("V1.9   ·   基线","V2.0   ·   互动预览")[j])
                if j:
                    center+=self.offset
                side=self.size_px
                p.drawImage(QRectF(center.x()-side/2,center.y()-side/2,side,side),
                            sample(self.key,self.name,phase,state,self.life.gaze if not state else None))
            p.setPen(QColor("#c7bddc"))
            caption="抓取中 · 松开回落" if self.life.held else next((k for k,v in ACTIONS.items() if v==self.name),"待机 · 移动鼠标或拖动右侧猫娘")
            if self.pending:
                caption+="　·　接下来 "+next(k for k,v in ACTIONS.items() if v==self.pending)
            p.drawText(QRectF(0,h-37,self.width(),24),Qt.AlignCenter,caption)
        finally:
            p.end()


class Player(QWidget):
    def __init__(self):
        super().__init__()
        if QApplication.platformName()=="offscreen":
            for name in ("msyh","msyhbd"):
                QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{name}.ttc")
        self.setWindowTitle("星穹衣橱   /   V2.0 动作对照")
        self.resize(930,630)
        self.setStyleSheet("""
            QWidget {background:#201d30;color:#f3edff;font:14px 'Microsoft YaHei UI'}
            QPushButton,QComboBox {background:#322d48;border:1px solid #49415e;border-radius:10px;padding:8px 13px}
            QPushButton:hover,QComboBox:hover {background:#544374}
            QPushButton:pressed {background:#756293}
            QCheckBox {padding:5px}
        """)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(16,16,16,16)
        layout.setSpacing(12)
        self.scene=s=Scene()
        header=QHBoxLayout()
        header.addWidget(QLabel("<b>星穹衣橱</b>　/　动作实验室"))
        header.addStretch()
        costumes=QComboBox()
        costumes.addItems(LABELS)
        costumes.currentIndexChanged.connect(lambda i:setattr(s,"key",COSTUMES[i]))
        header.addWidget(costumes)
        sizes=QComboBox()
        sizes.addItems(["320 px","256 px"])
        sizes.currentIndexChanged.connect(lambda i:setattr(s,"size_px",(320,256)[i]))
        header.addWidget(sizes)
        auto=QCheckBox("自主互动")
        auto.setChecked(True)
        auto.toggled.connect(lambda v:setattr(s,"auto",v))
        header.addWidget(auto)
        layout.addLayout(header)
        layout.addWidget(s,1)
        foot=QHBoxLayout()
        for label,key in ACTIONS.items():
            button=QPushButton(label)
            button.clicked.connect(lambda checked=False,k=key:s.play(k))
            foot.addWidget(button)
        layout.addLayout(foot)


if __name__=="__main__":
    app=QApplication([])
    window=Player()
    window.show()
    app.exec()
