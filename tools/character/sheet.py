"""把 PSD 每一層畫成一張總覽圖，檢查有沒有拆錯。用法：python sheet.py host.psd sheet.png"""
import sys
from need import need
need("PIL", "psd_tools")
from PIL import Image, ImageDraw
from psd_tools import PSDImage

p = PSDImage.open(sys.argv[1])
layers = [l for l in p.descendants() if not l.is_group()]
W = 230
s = Image.new("RGB", (W * 7, (W + 20) * ((len(layers) + 6) // 7)), (120, 170, 140))
d = ImageDraw.Draw(s)
for i, l in enumerate(layers):
    c = Image.new("RGBA", p.size)
    im = l.topil()
    if im:
        c.paste(im.convert("RGBA"), (l.left, l.top))
    c.thumbnail((W, W))
    x, y = i % 7 * W, i // 7 * (W + 20)
    s.paste(c, (x, y + 18), c)
    d.text((x + 4, y + 2), l.name, fill="white")
    print(l.name, (l.left, l.top), l.size)
s.save(sys.argv[2])
