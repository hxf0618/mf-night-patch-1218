#!/usr/bin/env python3
"""Night Shift Operator — a retro-futuristic mission patch, drawn from scratch.

Pure standard library: a small supersampling rasteriser (2x, box-downscaled
for anti-aliasing) paints the emblem pixel by pixel and writes a 1024x1024
PNG to /output/entry.png (MAKEFUN_OUTPUT_DIR overrides /output locally).

The patch: a robot operator in a bubble helmet on the night console, a
striped retro moon behind him, an orbit ring with a tiny satellite, and a
stitched mission-patch border. Lettering is a hand-drawn 5x7 bitmap font so
every word stays crisp and correctly spelled.
"""

import math
import os
import random
import struct
import zlib

W = H = 1024
SS = 2  # supersample factor

# Retro screen-print palette: deep navy, cream, signal orange, teal glow.
NAVY = (16, 24, 52)
NAVY2 = (26, 38, 78)
INK = (10, 14, 34)
CREAM = (246, 233, 205)
PAPER = (238, 220, 184)
ORANGE = (242, 118, 46)
RED = (205, 62, 44)
GOLD = (244, 183, 73)
TEAL = (46, 196, 182)
CYAN = (140, 240, 230)
STEEL = (58, 74, 110)


class Canvas:
    """RGB framebuffer in 1024-space, stored at SS resolution."""

    def __init__(self):
        self.w, self.h = W * SS, H * SS
        self.px = bytearray(self.w * self.h * 3)

    def set(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i:i + 3] = bytes(color)

    def blend(self, x, y, color, alpha):
        if 0 <= x < self.w and 0 <= y < self.h and alpha > 0:
            i = (y * self.w + x) * 3
            a = min(1.0, alpha)
            for k in range(3):
                self.px[i + k] = int(self.px[i + k] * (1 - a) + color[k] * a)

    def fill(self, color):
        self.px[:] = bytes(color) * (self.w * self.h)

    def vgradient(self, top, bottom, y0=0, y1=H):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            t = (yy / SS - y0) / max(1.0, (y1 - y0))
            c = tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3))
            row = bytes(c) * self.w
            self.px[yy * self.w * 3:(yy + 1) * self.w * 3] = row

    def span(self, yy, xa, xb, color, alpha=1.0):
        """Fill one horizontal run on row yy (device pixels), fast path solid."""
        xa, xb = max(0, xa), min(self.w, xb)
        if xb <= xa or not 0 <= yy < self.h:
            return
        i = (yy * self.w + xa) * 3
        if alpha >= 1.0:
            self.px[i:i + (xb - xa) * 3] = bytes(color) * (xb - xa)
        else:
            for xx in range(xa, xb):
                self.blend(xx, yy, color, alpha)

    def rect(self, x0, y0, x1, y1, color, alpha=1.0):
        for yy in range(max(0, int(y0 * SS)), min(self.h, int(y1 * SS))):
            self.span(yy, int(x0 * SS), int(x1 * SS), color, alpha)

    def rrect(self, x0, y0, x1, y1, r, color, alpha=1.0):
        self.rect(x0 + r, y0, x1 - r, y1, color, alpha)
        self.rect(x0, y0 + r, x1, y1 - r, color, alpha)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.ellipse(cx, cy, r, r, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0):
        for yy in range(max(0, int((cy - ry) * SS)), min(self.h, int((cy + ry) * SS) + 1)):
            dy = (yy / SS - cy) / ry
            if abs(dy) > 1:
                continue
            half = rx * math.sqrt(1 - dy * dy)
            self.span(yy, int((cx - half) * SS), int((cx + half) * SS) + 1, color, alpha)

    def ring(self, cx, cy, r, width, color, alpha=1.0, a0=0.0, a1=math.tau):
        steps = max(64, int(r * SS * 2))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            self.ellipse(cx + r * math.cos(a), cy + r * math.sin(a),
                         width / 2, width / 2, color, alpha)

    def polygon(self, pts, color, alpha=1.0):
        ys = [p[1] for p in pts]
        for yy in range(max(0, int(min(ys) * SS)), min(self.h, int(max(ys) * SS) + 1)):
            y = yy / SS
            nodes = []
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    nodes.append(x1 + (y - y1) / (y2 - y1) * (x2 - x1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(yy, int(nodes[i] * SS), int(nodes[i + 1] * SS) + 1, color, alpha)

    def line(self, x0, y0, x1, y1, width, color, alpha=1.0):
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist * SS))
        for i in range(steps + 1):
            t = i / steps
            self.ellipse(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                          width / 2, width / 2, color, alpha)

    def star(self, cx, cy, r, color, alpha=1.0):
        pts = []
        for i in range(8):
            a = -math.pi / 2 + i * math.pi / 4
            rad = r if i % 2 == 0 else r * 0.34
            pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
        self.polygon(pts, color, alpha)

    def text(self, x, y, s, scale, color, spacing=1.6, alpha=1.0):
        """Draw with the 5x7 bitmap font; returns the width used."""
        cx = x
        for ch in s.upper():
            glyph = FONT.get(ch, FONT[' '])
            for row, bits in enumerate(glyph):
                for col in range(5):
                    if bits & (16 >> col):
                        self.rect(cx + col * scale, y + row * scale,
                                  cx + (col + 1) * scale, y + (row + 1) * scale,
                                  color, alpha)
            cx += (5 + spacing) * scale
        return cx - x - spacing * scale

    def text_centered(self, cx, y, s, scale, color, spacing=1.6, alpha=1.0):
        width = len(s) * (5 + spacing) * scale - spacing * scale
        return self.text(cx - width / 2, y, s, scale, color, spacing, alpha)

    def save_png(self, path):
        # Box-downscale 2x. Each channel byte is widened into a 16-bit slot
        # so a whole row can be summed as one big integer (slot sums stay
        # under 1024, so nothing carries into the next slot) — this keeps
        # the pure-Python renderer comfortably inside the time limit.
        raw = bytearray()
        stride = self.w * 3

        def widen(row):
            buf = bytearray(len(row) * 2)
            buf[0::2] = row
            return int.from_bytes(buf, 'little')

        for y in range(H):
            raw.append(0)
            total = 0
            for r in (2 * y, 2 * y + 1):
                wide = widen(self.px[r * stride:(r + 1) * stride])
                total += wide + (wide >> 48)  # add the neighbouring pixel
            summed = (total >> 2).to_bytes(stride * 2, 'little')[0::2]
            out = bytearray(W * 3)
            out[0::3] = summed[0::6]
            out[1::3] = summed[1::6]
            out[2::3] = summed[2::6]
            raw += out

        def chunk(tag, data):
            body = tag + data
            return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body))

        png = (b'\x89PNG\r\n\x1a\n'
               + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress(bytes(raw), 6))
               + chunk(b'IEND', b''))
        with open(path, 'wb') as fh:
            fh.write(png)
        return len(png)


# Hand-drawn 5x7 bitmap font (rows top to bottom, bit 16 = leftmost pixel).
FONT = {
    ' ': [0, 0, 0, 0, 0, 0, 0],
    'A': [14, 17, 17, 31, 17, 17, 17], 'B': [30, 17, 17, 30, 17, 17, 30],
    'C': [14, 17, 16, 16, 16, 17, 14], 'D': [30, 17, 17, 17, 17, 17, 30],
    'E': [31, 16, 16, 30, 16, 16, 31], 'F': [31, 16, 16, 30, 16, 16, 16],
    'G': [14, 17, 16, 23, 17, 17, 15], 'H': [17, 17, 17, 31, 17, 17, 17],
    'I': [14, 4, 4, 4, 4, 4, 14], 'J': [7, 2, 2, 2, 2, 18, 12],
    'K': [17, 18, 20, 24, 20, 18, 17], 'L': [16, 16, 16, 16, 16, 16, 31],
    'M': [17, 27, 21, 21, 17, 17, 17], 'N': [17, 25, 21, 19, 17, 17, 17],
    'O': [14, 17, 17, 17, 17, 17, 14], 'P': [30, 17, 17, 30, 16, 16, 16],
    'Q': [14, 17, 17, 17, 21, 18, 13], 'R': [30, 17, 17, 30, 20, 18, 17],
    'S': [15, 16, 16, 14, 1, 1, 30], 'T': [31, 4, 4, 4, 4, 4, 4],
    'U': [17, 17, 17, 17, 17, 17, 14], 'V': [17, 17, 17, 17, 17, 10, 4],
    'W': [17, 17, 17, 21, 21, 27, 17], 'X': [17, 10, 4, 4, 4, 10, 17],
    'Y': [17, 17, 10, 4, 4, 4, 4], 'Z': [31, 1, 2, 4, 8, 16, 31],
    '0': [14, 17, 19, 21, 25, 17, 14], '1': [4, 12, 4, 4, 4, 4, 14],
    '2': [14, 17, 1, 2, 4, 8, 31], '3': [31, 2, 4, 2, 1, 17, 14],
    '4': [2, 6, 10, 18, 31, 2, 2], '5': [31, 16, 30, 1, 1, 17, 14],
    '6': [6, 8, 16, 30, 17, 17, 14], '7': [31, 1, 2, 4, 8, 8, 8],
    '8': [14, 17, 17, 14, 17, 17, 14], '9': [14, 17, 17, 15, 1, 2, 12],
    ':': [0, 4, 0, 0, 0, 4, 0], '.': [0, 0, 0, 0, 0, 12, 12],
    '-': [0, 0, 0, 31, 0, 0, 0], '!': [4, 4, 4, 4, 4, 0, 4],
    "'": [4, 4, 8, 0, 0, 0, 0], '/': [1, 1, 2, 4, 8, 16, 16],
    '*': [0, 21, 14, 31, 14, 21, 0],
}


def draw_patch(cv):
    rng = random.Random(3115)
    cx, cy = 512, 500

    # --- backdrop: night field with a halftone fade at the corners ---
    cv.vgradient((10, 14, 38), (24, 20, 58))
    for gy in range(28, H, 46):
        for gx in range(28, W, 46):
            d = math.hypot(gx - cx, gy - cy)
            if d > 478:
                cv.ellipse(gx, gy, 3.2, 3.2, (52, 58, 108))
    for _ in range(90):
        x, y = rng.uniform(20, 1004), rng.uniform(20, 1004)
        if math.hypot(x - cx, y - cy) > 470:
            cv.star(x, y, rng.uniform(3, 7), CREAM, rng.uniform(0.35, 0.9))

    # --- the patch itself: stacked rings, stitched edge ---
    cv.ellipse(cx, cy, 462, 462, INK)                 # drop shadow edge
    cv.ellipse(cx, cy - 8, 462, 462, CREAM)
    cv.ellipse(cx, cy - 8, 436, 436, ORANGE)
    cv.ellipse(cx, cy - 8, 414, 414, NAVY)
    for i in range(72):                               # stitching dashes
        a = i / 72 * math.tau
        x, y = cx + 449 * math.cos(a), cy - 8 + 449 * math.sin(a)
        cv.line(x - 7 * math.sin(a), y - 8 + 7 * math.cos(a) + 8,
                x + 7 * math.sin(a), y - 8 - 7 * math.cos(a) + 8, 4.5, RED)

    # --- inner sky, clipped by hand to the inner circle via row spans ---
    inner = 414
    for yy in range(cy - 8 - inner, cy - 8 + inner):
        t = (yy - (cy - 8 - inner)) / (2 * inner)
        c = tuple(int(NAVY2[k] + (NAVY[k] - NAVY2[k]) * t) for k in range(3))
        half = math.sqrt(max(0, inner * inner - (yy - (cy - 8)) ** 2))
        cv.rect(cx - half, yy, cx + half, yy + 1, c)
    for _ in range(120):                              # stars in the sky
        a, r = rng.uniform(0, math.tau), inner * math.sqrt(rng.uniform(0, 0.96))
        x, y = cx + r * math.cos(a), cy - 8 + r * math.sin(a)
        if y < 640:
            cv.star(x, y, rng.uniform(2.5, 6.5), CREAM, rng.uniform(0.4, 1.0))

    # --- retro striped moon behind the operator ---
    mx, my, mr = 512, 408, 252
    cv.ellipse(mx, my, mr, mr, GOLD)
    bands = [(ORANGE, 452), (RED, 492), (ORANGE, 528), (RED, 560)]
    for color, y0 in bands:                           # sunset stripes, moon-clipped
        for yy in range(y0, min(y0 + 17, my + mr)):
            half = math.sqrt(max(0, mr * mr - (yy - my) ** 2))
            cv.rect(mx - half, yy, mx + half, yy + 1, color)
    cv.ellipse(mx - 118, my - 128, 34, 34, (250, 205, 110))   # crater shading
    cv.ellipse(mx + 132, my - 84, 24, 24, (250, 205, 110))
    cv.ellipse(mx + 66, my - 168, 17, 17, (250, 205, 110))

    # --- orbit ring + satellite, tilted around the helmet ---
    tilt = -0.32
    for i in range(160):
        a = i / 160 * math.tau
        ex, ey = 352 * math.cos(a), 118 * math.sin(a)
        x = cx + ex * math.cos(tilt) - ey * math.sin(tilt)
        y = 420 + ex * math.sin(tilt) + ey * math.cos(tilt)
        if math.sin(a) < 0.15:                       # far side only; near side later
            cv.ellipse(x, y, 4.5, 4.5, TEAL)
    sx, sy = 806, 300                                 # satellite on the ring
    cv.rrect(sx - 17, sy - 13, sx + 17, sy + 13, 5, CREAM)
    cv.rect(sx - 62, sy - 9, sx - 20, sy + 9, TEAL)
    cv.rect(sx + 20, sy - 9, sx + 62, sy + 9, TEAL)
    for px in (sx - 52, sx - 38, sx + 30, sx + 44):
        cv.line(px, sy - 9, px, sy + 9, 3, NAVY)
    cv.ellipse(sx, sy, 6, 6, RED)
    cv.star(196, 268, 17, CREAM)
    cv.star(828, 470, 12, GOLD)

    # --- operator bust: shoulders, uniform, chest console ---
    cv.polygon([(292, 852), (330, 668), (430, 612), (594, 612), (694, 668), (732, 852)],
               (36, 52, 96))
    cv.polygon([(292, 852), (330, 668), (430, 612), (512, 612), (512, 852)], (44, 64, 116))
    cv.polygon([(452, 618), (512, 700), (572, 618), (540, 606), (512, 640), (484, 606)],
               ORANGE)                                # collar V
    cv.rrect(398, 688, 626, 762, 16, INK)             # chest console
    cv.rrect(398, 688, 626, 762, 16, STEEL)
    cv.rrect(410, 698, 614, 752, 12, (14, 30, 46))
    for i, col in enumerate((TEAL, GOLD, RED, TEAL, ORANGE)):
        cv.ellipse(448 + i * 42, 718, 10, 10, col)
    for i in range(7):                                # equaliser bars
        hgt = [16, 30, 22, 38, 26, 34, 18][i]
        cv.rect(432 + i * 24, 746 - hgt // 2, 446 + i * 24, 746, TEAL if i % 2 else CYAN)
    cv.star(668, 700, 15, GOLD)                       # mission star on shoulder
    cv.rrect(320, 682, 392, 716, 8, RED)              # name plate
    cv.text_centered(356, 690, 'N-1', 3.4, CREAM, spacing=1.2)

    # --- helmet: bubble dome, face screen, headset, antenna ---
    cv.line(512, 196, 512, 128, 9, CREAM)
    cv.star(512, 112, 21, GOLD)
    cv.ellipse(512, 392, 196, 196, (214, 232, 244))   # glass dome
    cv.ellipse(512, 392, 196, 196, (120, 180, 220), 0.25)
    cv.rrect(392, 292, 632, 500, 58, (18, 34, 58))    # face screen
    cv.rrect(404, 304, 620, 488, 48, (12, 44, 62))
    for yy in range(316, 488, 14):                    # scanlines
        cv.rect(416, yy, 608, yy + 3, (20, 70, 92), 0.65)
    # calm, awake-at-3am eyes: bright capsules with pupils looking up-left
    for ex in (462, 562):
        cv.rrect(ex - 30, 356, ex + 30, 420, 28, CYAN)
        cv.ellipse(ex - 7, 380, 11, 15, INK)
        cv.ellipse(ex - 11, 372, 4, 5, CREAM)
    cv.rrect(420, 330, 492, 342, 6, TEAL)             # brows, gently raised
    cv.rrect(532, 330, 604, 342, 6, TEAL)
    cv.ring(512, 428, 26, 8, CYAN, a0=math.pi * 0.15, a1=math.pi * 0.85)  # small smile
    cv.ellipse(428, 438, 17, 11, ORANGE, 0.75)        # cheek lights
    cv.ellipse(596, 438, 17, 11, ORANGE, 0.75)
    # headset: band over the dome + ear cups + mic boom
    cv.ring(512, 392, 204, 17, RED, a0=math.pi * 1.08, a1=math.pi * 1.92)
    cv.rrect(292, 372, 338, 452, 16, RED)
    cv.rrect(686, 372, 732, 452, 16, RED)
    cv.ellipse(315, 412, 12, 12, GOLD)
    cv.ellipse(709, 412, 12, 12, GOLD)
    cv.line(706, 448, 622, 512, 9, CREAM)
    cv.ellipse(614, 516, 13, 13, INK)
    cv.ellipse(614, 516, 7, 7, RED)
    # glass highlight sweep
    cv.polygon([(392, 470), (470, 252), (522, 252), (452, 470)], CREAM, 0.20)
    cv.polygon([(470, 470), (532, 300), (556, 300), (502, 470)], CREAM, 0.13)
    cv.ring(512, 392, 196, 10, CREAM)
    cv.rrect(430, 556, 594, 596, 18, STEEL)           # neck ring
    cv.rrect(430, 556, 594, 574, 9, GOLD)

    # near side of the orbit ring, crossing in front of the shoulders
    for i in range(160):
        a = i / 160 * math.tau
        if math.sin(a) < 0.15:
            continue
        ex, ey = 352 * math.cos(a), 118 * math.sin(a)
        x = cx + ex * math.cos(tilt) - ey * math.sin(tilt)
        y = 420 + ex * math.sin(tilt) + ey * math.cos(tilt)
        cv.ellipse(x, y, 4.5, 4.5, TEAL)

    # --- console desk strip along the bottom of the circle ---
    cv.polygon([(238, 852), (786, 852), (742, 764), (282, 764)], (24, 34, 70))
    cv.line(282, 764, 742, 764, 6, TEAL)
    for i in range(9):                                # desk keys
        cv.rrect(330 + i * 44, 792, 362 + i * 44, 816, 6,
                 (TEAL, GOLD, ORANGE)[i % 3] if i in (2, 5, 7) else STEEL)
    # coffee mug, the true night-shift instrument
    cv.rrect(690, 700, 742, 764, 9, CREAM)
    cv.ring(750, 732, 17, 8, CREAM, a0=-math.pi / 2, a1=math.pi / 2)
    cv.rect(690, 700, 742, 714, RED)
    for dx in (704, 724):
        cv.line(dx, 688, dx - 6, 664, 5, CREAM, 0.8)
        cv.line(dx - 6, 664, dx + 2, 642, 5, CREAM, 0.55)

    # --- lettering: ribbon banner + patch text ---
    cv.polygon([(196, 852), (252, 852), (252, 916), (196, 940)], RED)   # ribbon tails
    cv.polygon([(828, 852), (772, 852), (772, 916), (828, 940)], RED)
    cv.rrect(238, 838, 786, 922, 18, ORANGE)
    cv.rrect(238, 838, 786, 922, 18, ORANGE)
    cv.rect(238, 838, 786, 852, GOLD)
    cv.text_centered(512, 856, 'NIGHT SHIFT', 7.6, INK, spacing=2.0)
    cv.text_centered(512, 946, 'OPERATOR', 5.2, CREAM, spacing=4.2)
    cv.star(298, 962, 11, GOLD)
    cv.star(726, 962, 11, GOLD)
    cv.text(214, 196, 'EST', 4.2, CREAM, spacing=1.6)
    cv.text(202, 232, '03:00', 4.6, (255, 128, 92), spacing=1.4)
    cv.text(736, 196, 'SOL', 4.2, CREAM, spacing=1.6)
    cv.text(742, 232, 'N-1', 4.6, (255, 128, 92), spacing=1.4)


def main():
    cv = Canvas()
    draw_patch(cv)
    out_dir = os.environ.get('MAKEFUN_OUTPUT_DIR', '/output')
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError:
        out_dir = 'output'
        os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, 'entry.png')
    size = cv.save_png(path)
    print(f'wrote {path}: {W}x{H}, {size} bytes')


if __name__ == '__main__':
    main()
