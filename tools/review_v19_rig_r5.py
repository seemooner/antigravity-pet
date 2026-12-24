from draw_v19_r5 import *
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QCheckBox
from PySide6.QtWidgets import QApplication,QWidget,QPushButton,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QSlider
from PySide6.QtCore import QTimer,QElapsedTimer
from PySide6.QtGui import QPixmap
packs=[MotionPack(out/n) for n in names]
packs.insert(3,original)
out=root/"out/v19-r5"
labels=['虹彩气球','黑钻 Carbon','紫电工坊','星穹礼服 · 原版对照','晴空汽水']
def frame(pack,n,i):
    if pack is not original and n in RIGGED:
        return draw(None,1,n,i/(len(pack.tracks[n].frames)-1),[0,1,2,None,3][packs.index(pack)])
    _,_,x,y,w,h,_=pack.tracks[n].frames[i]
    raw=pack.decode(n,i)
    a=QImage(320,320,fmt);a.fill(0)
    if raw:
        tr=pack.tracks[n]
        s=tr.scale
        p=QPainter(a);p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(x*s+160*(1-s)+320*tr.offset[0],y*s+320*(1-s)+320*tr.offset[1],w*s,h*s),QImage(raw,w,h,4*w,fmt));p.end()
    return a
def verify():
    for label,pack in zip(labels,packs):
        assert set(pack.tracks)==set(original.tracks)
        count=0
        for n,tr in pack.tracks.items():
            assert tr.ends==original.tracks[n].ends
            for i,row in enumerate(tr.frames):
                raw=pack.decode(n,i)
                assert len(raw)==row[4]*row[5]*4
                count+=1
        print(label,count,flush=True)
def contact():
    img=QImage(1120,914,fmt);img.fill(QColor('#222335'))
    p=QPainter(img);p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setPen(QColor('#efe7ff'))
    f=p.font();f.setPixelSize(17);p.setFont(f)
    for x,(pack,label) in enumerate(zip(packs,labels)):
        p.drawText(224*x,5,224,35,Qt.AlignCenter,label)
        for y,(n,t) in enumerate([('quota',.5),('wave_both',.45),('drink',.5),('desk',.63)]):
            p.drawImage(QRectF(224*x+2,40+218*y,218,218),frame(pack,n,int(len(pack.tracks[n].frames)*t)))
    p.end();img.save(str(out/'poses.png'))
class Review(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("V1.9   /   五套造型动作审片")
        self.setStyleSheet("QWidget{background:#222335;color:#f0edf9;font:14px 'Microsoft YaHei UI'} QPushButton,QComboBox{background:#424263;padding:7px;border-radius:6px}")
        v=QVBoxLayout(self);row=QHBoxLayout();v.addLayout(row)
        self.mode=QComboBox();row.addWidget(self.mode)
        for n,title in zip(original.tracks,'待机 提起 悬停 落地 额度 眨眼 猫耳 挥手 摸头 开心 害羞 回望 哈欠 左看 右看 左贴边 右贴边 左探头 右探头 趴桌 伸展揉眼 喝饮料 双手挥手'.split()):
            self.mode.addItem(title+'   '+n,n)
        self.speed=QComboBox();self.speed.addItems(['1×','0.5×','0.25×']);row.addWidget(self.speed)
        self.sizebox=QComboBox();self.sizebox.addItems(['256 px','320 px']);row.addWidget(self.sizebox)
        self.follow=QCheckBox("跟随鼠标")
        self.follow.setChecked(True)
        self.eyes=[[0.,0.] for _ in packs]
        row.addWidget(self.follow)
        self.paused=False;self.ms=0;self.i=0
        for title,fn in [('上一帧',lambda:self.step(-1)),('播放 / 暂停',self.pause),('下一帧',lambda:self.step(1))]:
            b=QPushButton(title);b.clicked.connect(fn);row.addWidget(b)
        self.info=QLabel();row.addWidget(self.info)
        line=QHBoxLayout();v.addLayout(line)
        self.images=[]
        for name in labels:
            col=QVBoxLayout();line.addLayout(col)
            l=QLabel();l.setAlignment(Qt.AlignCenter);col.addWidget(l);self.images.append(l)
            title=QLabel(name);title.setAlignment(Qt.AlignCenter);col.addWidget(title)
        self.mode.setCurrentIndex(self.mode.findData("stretch_rub"))
        self.mode.currentIndexChanged.connect(self.reset)
        self.clock=QElapsedTimer();self.clock.start()
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(16)
    def reset(self):
        self.ms=self.i=0
    def pause(self):
        self.paused=not self.paused
    def step(self,d):
        self.paused=True
        tr=original.tracks[self.mode.currentData()]
        self.i=(self.i+d)%len(tr.frames)
        self.ms=tr.ends[self.i-1] if self.i else 0
    def tick(self):
        dt=self.clock.restart()
        n=self.mode.currentData();tr=original.tracks[n]
        if not self.paused:self.ms=(self.ms+dt/(2**self.speed.currentIndex()))%tr.ends[-1]
        self.i=tr.frame_at(self.ms)
        size=min(int(self.sizebox.currentText()[:3]),(self.screen().availableGeometry().width()-80)//5)
        self.info.setText(f'{self.i+1} / {len(tr.frames)}  ·  {size}px')
        cursor=QCursor.pos()
        for j,(l,pack) in enumerate(zip(self.images,packs)):
            if self.follow.isChecked() and n in RIGGED-{'gaze_left','gaze_right','tail_glance'} and pack is not original:
                local=l.mapFromGlobal(cursor)
                delta=(local.x()-l.width()/2,local.y()-l.height()/2+size*.11)
                if not self.paused:
                    for axis,value in enumerate(delta):
                        target=math.tanh(value/(size*.60))
                        self.eyes[j][axis]+=(target-self.eyes[j][axis])*(1-math.exp(-dt/95))
                image=draw(None,1,n,self.i/(len(tr.frames)-1),j if j<3 else 3,self.eyes[j])
            else:
                image=frame(pack,n,self.i)
            l.setPixmap(QPixmap.fromImage(image).scaled(size,size,Qt.KeepAspectRatio,Qt.SmoothTransformation))
if __name__=='__main__':
    app=QApplication([])
    from PySide6.QtGui import QFontDatabase,QFont
    QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")
    app.setFont(QFont("Microsoft YaHei UI"))
    if '--check' in sys.argv:
        contact();verify()
        w=Review();w.show();app.processEvents();w.timer.stop()
        for size in (256,320):
            w.sizebox.setCurrentIndex(int(size==320))
            for j in range(23):
                w.mode.setCurrentIndex(j);w.step(1);w.tick();w.step(-1);w.tick()
                assert all(not l.pixmap().isNull() for l in w.images)
        for s in range(4):
            samples=[draw(None,1,'idle',.2,s,v) for v in ((1,0),(-1,0),(0,1),(0,-1))]
            assert len({bytes(a.constBits()) for a in samples})==4
        print('PASS 4 directions / 4 outfits, review step 23 tracks')
    else:
        w=Review();w.show();sys.exit(app.exec())

