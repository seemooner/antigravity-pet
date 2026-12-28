from pathlib import Path
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtGui import QImage,QPainter
from PIL import Image
import io,sys
from PySide6.QtCore import QBuffer,QIODevice
root=Path(__file__).resolve().parents[1]/'branding'
svg=QSvgRenderer(str(root/'antigravity.svg'))
assert svg.isValid()
im=QImage(1024,1024,QImage.Format_ARGB32)
im.fill(0)
p=QPainter(im)
svg.render(p)
p.end()
b=QBuffer()
b.open(QIODevice.WriteOnly)
im.save(b,'PNG')
Image.open(io.BytesIO(bytes(b.data()))).save(root/'antigravity.ico',sizes=[(n,n) for n in (16,20,24,32,40,48,64,128,256)])
