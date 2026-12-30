"""把角色圖送到 See-through 線上版拆圖層。用法：python split.py host.png host.psd（圖會上傳到 Hugging Face）"""
import shutil, sys, time
from need import need
need("gradio_client")
from gradio_client import Client, handle_file

src, dst = sys.argv[1:3]
t = time.time()
r = Client("24yearsold/see-through-demo", token=False, verbose=False).predict(
    image=handle_file(src), resolution=1024, seed=42, tblr_split=True, api_name="/inference")
p = r[0] if isinstance(r, (list, tuple)) else r
shutil.copy(p if isinstance(p, str) else p["path"], dst)
print(f"{time.time() - t:.0f} 秒，存成 {dst}")
