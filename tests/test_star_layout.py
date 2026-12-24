import unittest
from PySide6.QtCore import QRect
from star_layout import arrange


class LayoutTest(unittest.TestCase):
    def test_work_areas(self):
        for left,top,w,h in [(0,0,2048,1112),(-1707,-120,1707,920),(0,44,1280,676),(60,0,800,560)]:
            area=QRect(left,top,w,h)
            for size in (192,256,320,448):
                for x in (0,(w-size)//2,w-size):
                    for y in (0,(h-size)//2,h-size):
                        for order in ([],[1],[2],[1,2],[2,1]):
                            for dock in (None,True):
                                pet=QRect(left+x,top+y,size,size)
                                result=arrange(area,pet,order,dock)
                                if w>=1280:
                                    self.assertIn(0,result)
                                    if order:
                                        self.assertIn(order[0],result)
                                if w>=1707:
                                    self.assertEqual(len(result),len(order)+1)
                                seen=[pet]
                                for rect in result.values():
                                    self.assertTrue(area.contains(rect))
                                    self.assertFalse(any(rect.intersects(other) for other in seen))
                                    seen.append(rect)

    def test_flip(self):
        area=QRect(0,0,1920,1000)
        for x in (0,1600):
            q=arrange(area,QRect(x,600,320,320),[1,2])[1]
            self.assertEqual(q.x()>x,x==0)
