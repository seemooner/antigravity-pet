from review_v19_rig_polish import *
from PySide6.QtCore import QBuffer,QIODevice
import struct,zlib
def chunk(f,tag,data):
    f.write(struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)))
frames=[(n,min(i*50,tr.ends[-1]-1)) for n in ('wave_both','stretch_rub','drink','gaze_left','gaze_right','ear_twitch','tail_glance') for tr in [original.tracks[n]] for i in range(0,(tr.ends[-1]+49)//50,1)]
with (out/'motion.png').open('wb') as f:
    f.write(b'\x89PNG\r\n\x1a\n')
    seq=0
    for ix,(n,ms) in enumerate(frames):
        a=QImage(900,180,QImage.Format_RGBA8888);a.fill(QColor('#222335'))
        p=QPainter(a);p.setRenderHint(QPainter.SmoothPixmapTransform)
        for j,pack in enumerate(packs):
            p.drawImage(QRectF(j*180,0,180,180),frame(pack,n,pack.tracks[n].frame_at(ms)))
        p.end()
        buf=QBuffer();buf.open(QIODevice.WriteOnly);assert a.save(buf,'PNG')
        data=bytes(buf.data())
        if ix==0:
            chunk(f,b'IHDR',data[16:29]);chunk(f,b'acTL',struct.pack('>II',len(frames),0))
        chunk(f,b'fcTL',struct.pack('>IIIIIHHBB',seq,900,180,0,0,50,1000,0,0));seq+=1
        pos=8
        while pos<len(data):
            length=int.from_bytes(data[pos:pos+4],'big')
            if data[pos+4:pos+8]==b'IDAT':
                raw=data[pos+8:pos+8+length]
                if ix==0:chunk(f,b'IDAT',raw)
                else:chunk(f,b'fdAT',struct.pack('>I',seq)+raw);seq+=1
            pos+=12+length
    chunk(f,b'IEND',b'')
print(len(frames))
