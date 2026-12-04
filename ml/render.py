"""Dot-map renderer shared by training and (re-implemented in js/model.js) the browser.
Keep in sync with renderDots() in translator/static/translator/js/model.js:
grid 32, supersample 4, dot radius 2.2 % of the hand size, margin 1.15 (+2 %)."""
import numpy as np
G, SS, RF = 32, 4, 0.022

def render_dots(pts):
    pts = np.asarray(pts, float)
    x0, y0 = pts.min(0); x1, y1 = pts.max(0)
    s = max(x1 - x0, y1 - y0, 1e-6); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    half = s / 2 * 1.15 + 0.02 * s; k = G / (2 * half); r = RF * s * k; N = G * SS
    hit = np.zeros((N, N), bool)
    ii = (np.arange(N) + 0.5) / SS
    for x, y in pts:
        gx, gy = (x - cx) * k + G / 2, (y - cy) * k + G / 2
        hit |= ((ii[None, :] - gx) ** 2 + (ii[:, None] - gy) ** 2) <= r * r
    return hit.reshape(G, SS, G, SS).mean((1, 3)).astype(np.float32).ravel()
