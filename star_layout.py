"""All geometry is in Qt logical pixels. Enumerate safe rectangles before folding."""
from PySide6.QtCore import QRect


def arrange(area, pet, order, dock=None):
    area = area.adjusted(6, 6, -6, -6)
    gap = 10
    def candidates(w, h, anchor):
        if w > area.width() or h > area.height():
            return []
        x = max(area.left(), min(anchor.center().x()-w//2, area.right()+1-w))
        y = max(area.top(), min(anchor.bottom()+1-h, area.bottom()+1-h))
        items = {"left": QRect(anchor.left()-gap-w, y, w, h),
                 "right": QRect(anchor.right()+gap+1, y, w, h),
                 "top": QRect(x, anchor.top()-gap-h, w, h),
                 "bottom": QRect(x, anchor.bottom()+1+gap, w, h)}
        sides = ["left","right"] if anchor.center().x() > area.center().x() else ["right","left"]
        if not dock:
            # A detached pet can carry the capsule below or above its sprite.
            keys = ["bottom","top"]+sides if w == 236 else sides+["top","bottom"]
        else:
            keys = sides+["bottom","top"]
        return [items[k] for k in keys if area.contains(items[k])]

    for count in range(len(order), -1, -1):
        for w,h in ((360,374),(318,342),(282,310)):
            for pill in candidates(236,54,pet):
                result = {0:pill}
                cluster = pet.united(pill)
                def fit(i):
                    if i == count:
                        return True
                    anchors = ([result[order[i-1]]] if i else []) + [cluster, pet, pill]
                    for anchor in anchors:
                        for rect in candidates(w,h,anchor):
                            if any(rect.adjusted(-4,-4,4,4).intersects(r) for r in (pet,*result.values())):
                                continue
                            result[order[i]] = rect
                            if fit(i+1):
                                return True
                            del result[order[i]]
                    return False
                if fit(0):
                    return result
    # Extremely small work areas: the user can still open the normal detail windows.
    return {}
