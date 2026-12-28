"""依設定檔修圖層，輸出給 pack.cjs 用的 .rgba。用法：python fix.py neko.json <工作資料夾>
工作資料夾要有 host.psd（拆好的圖層）和 open.png（張嘴版）。座標都是 1024x1024 畫布。"""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from psd_tools import PSDImage

cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
work = Path(sys.argv[2])
psd = PSDImage.open(work / "host.psd")
N = 1024
assert psd.size == (N, N), "圖層檔要是 1024x1024"


def full(name):
    c = Image.new("RGBA", (N, N))
    l = next(l for l in psd.descendants() if l.name == name)
    c.paste(l.topil().convert("RGBA"), (l.left, l.top))
    return np.array(c)


def save(name, a):
    np.asarray(a).clip(0, 255).round().astype("uint8").tofile(work / f"{name}.rgba")


def closed_mouth(box):
    """閉嘴層會帶一塊膚色，只留線條。"""
    m = full("mouth").astype(float)
    skin = np.median(m[m[..., 3] > 200][:, :3], axis=0)
    x0, y0, x1, y1 = box
    keep = np.zeros((N, N))
    keep[y0:y1, x0:x1] = 1
    m[..., 3] *= np.clip((np.abs(m[..., :3] - skin).max(2) - 22) / 40, 0, 1) * keep
    save("mouth_close", m)


def open_mouth(crop, inner):
    """從張嘴版切出嘴巴。crop 要留一圈膚色，inner 是嘴巴在 crop 內的範圍。"""
    x0, y0, x1, y1 = crop
    r = np.array(Image.open(work / "open.png").convert("RGB")).astype(float)[y0:y1, x0:x1]
    yy, xx = np.mgrid[0:r.shape[0], 0:r.shape[1]]
    b = np.zeros(r.shape[:2], bool)
    b[:5] = b[-5:] = b[:, :6] = b[:, -6:] = True
    A = np.c_[xx[b], yy[b], np.ones(b.sum())]
    G = np.c_[xx.ravel(), yy.ravel(), np.ones(xx.size)]
    skin = np.dstack([(G @ np.linalg.lstsq(A, r[..., c][b], rcond=None)[0]).reshape(xx.shape) for c in range(3)])
    a = np.clip((np.abs(r - skin).max(2) - 10) / 26, 0, 1)
    k = np.zeros_like(b)
    i0, j0, i1, j1 = inner
    k[j0:j1, i0:i1] = (a > .5)[j0:j1, i0:i1]
    f = np.zeros_like(k)
    for x in range(k.shape[1]):
        q = np.flatnonzero(k[:, x])
        if len(q):
            f[q[0]:q[-1] + 1, x] = True
    near = np.array(Image.fromarray(f.astype("uint8") * 255).filter(ImageFilter.MaxFilter(5))) > 0
    a = np.where(f, 1, np.where(near, a, 0))
    edge = np.zeros_like(a)
    edge[4:-4, 4:-4] = 1
    a *= edge
    rgb = np.where(a[..., None] > .02, (r - skin * (1 - a[..., None])) / np.maximum(a, .02)[..., None], r)
    save("mouth_open", np.dstack([rgb.clip(0, 255), a * 255]))


def head_and_clip(clip, bow_y):
    """髮飾從 headwear 拆出來（之後放到瀏海上面）；bow_y 以下是和後髮重複的蝴蝶結，刪掉。"""
    h = full("headwear")
    if clip:
        h = cut_clip(h, clip)
    if bow_y:
        h[bow_y:] = 0
    save("headwear", h)


def cut_clip(h, clip):
    yy, xx = np.mgrid[0:N, 0:N]
    right = np.interp(yy, clip["cut_y"], clip["cut_x"])
    m = (yy > clip["top"]) & (yy < clip["bottom"]) & (xx > clip["left"]) & (xx < right) & (h[..., 3] > 0)
    c = h.copy()
    c[~m] = 0
    save("clip", c)
    h[m] = 0
    return h


def back_hair(top, bottom, color):
    """後髮中間是空的，轉頭會透出背景，用暗色補滿。"""
    b = full("back hair").astype(float)
    C = N // 2
    fill = np.zeros((N, N))
    for y in range(top, bottom):
        L, R = np.flatnonzero(b[y, :C, 3] > 200), np.flatnonzero(b[y, C:, 3] > 200)
        if len(L) and len(R):
            fill[y, L[-1] - 3:C + R[0] + 4] = 1
    f = np.array(Image.fromarray((fill * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.2)))[..., None] / 255
    a = b[..., 3:] / 255
    oa = a + f * (1 - a)
    rgb = (b[..., :3] * a + np.array(color, float) * f * (1 - a)) / np.maximum(oa, 1e-4)
    save("back_hair", np.dstack([rgb, oa * 255]))


def eyelids(x0, width, y, arch, mirror, color):
    """畫閉眼線；mirror 是左右眼 x 座標相加的值。"""
    S = 4
    top = y - 112
    t = np.linspace(0, 1, 80)
    xs, ys = x0 + t * width, y - arch * np.sin(np.pi * (.12 + t * .8))
    w = 1.2 + 6.2 * np.sin(np.pi * (t * .86 + .06)) ** .7
    line = [(a, b - c) for a, b, c in zip(xs, ys, w)] + [(a, b + c * .55) for a, b, c in zip(xs[::-1], ys[::-1], w[::-1])]
    lashes = [[(x0 + a - 5, y + b + 5), (x0 + e, y + g), (x0 + a + 7, y + b - 1)] for a, b, e, g in ((8, -13, -7, -18), (20, -23, 8, -32))]
    for n in (1, 2):
        im = Image.new("L", (N * S, 200 * S))
        d = ImageDraw.Draw(im)
        for poly in [line] + lashes:
            d.polygon([(((mirror - a) if n == 2 else a) * S, (b - top) * S) for a, b in poly], fill=255)
        o = np.zeros((N, N, 4))
        o[..., :3] = color
        o[top:top + 200, :, 3] = np.array(im.resize((N, 200), Image.LANCZOS))
        save(f"eye_close-{n}", o)


closed_mouth(cfg["mouth_close"])
open_mouth(cfg["mouth_open"], cfg["mouth_open_inner"])
if cfg.get("clip") or cfg.get("bow_y"):
    head_and_clip(cfg.get("clip"), cfg.get("bow_y"))
if cfg.get("back_hair"):
    back_hair(**cfg["back_hair"])
if cfg.get("eyelids"):
    eyelids(**cfg["eyelids"])
