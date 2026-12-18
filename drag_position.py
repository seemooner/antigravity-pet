"""Constrain the pet at exterior edges and preserve the grab across shared edges."""


def clamp_origin(x, y, width, height, work, shared=()):
    left, top, right, bottom = work  # right and bottom are exclusive.
    if "left" not in shared:
        x = max(x, left)
    if "right" not in shared:
        x = min(x, max(left, right - width))
    if "top" not in shared:
        y = max(y, top)
    if "bottom" not in shared:
        y = min(y, max(top, bottom - height))
    return x, y


def physical_point(screen, point):
    # Qt on Windows scales screen sizes but keeps native desktop origins.
    x, y, _, _, scale = screen
    return x + round((point[0]-x)*scale), y + round((point[1]-y)*scale)


def shared_sides(screen, screens, cursor):
    x, y, w, h, scale = screen
    px, py = physical_point(screen, cursor)
    probes = {"left": (x-1, py), "right": (x+round(w*scale), py),
              "top": (px, y-1), "bottom": (px, y+round(h*scale))}
    return {side for side, (a, b) in probes.items()
            for sx, sy, sw, sh, ratio in screens if (sx, sy) != (x, y)
            and sx <= a < sx+round(sw*ratio) and sy <= b < sy+round(sh*ratio)}
