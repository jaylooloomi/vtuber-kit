"""Rebuild all registered layer packs: python studio/export_layers.py [output-dir].

Requires Python 3.9+, Playwright and Chromium. All image work runs in Chromium
using the same ES modules as Studio. The loopback server closes on completion.
"""
import argparse
import asyncio
from base64 import b64decode
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from shutil import which
from threading import Thread
from zipfile import ZipFile, ZIP_DEFLATED

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent
FRONT = """underpaint hairBackL hairBackR costume shoulderL shoulderR neck
earL earR hairRoots face forehead nose browL browR hairCrown hairSideL hairSideR
bangL bangCenter bangR""".split()
BODY = """underpaint hairBackL hairBackR costume shoulderL shoulderR neck
earL earR face nose hairCrown browL hairSideL bangL browR hairSideR bangR bangCenter""".split()
EYES = [f"eye{side}_{part}" for side in "LR"
        for part in ("skin", "sclera", "iris", "highlight", "lowerLashes", "lashes", "crease", "closed")]
LIPS = ["cavity", "teeth", "tongue", "upperLip", "lowerLip"]
MOUTH = LIPS + ["mouthNeutral"] + ["mouth" + key for key in "AIUEO"]
GROUPS = {"body": FRONT, "eyes": EYES, "mouth": MOUTH}
PROFILE_GROUPS = {**GROUPS, "body": BODY}

EXPORT = """async ([index,side])=>{
  const {avatars}=await import('./avatars.js')
  const {bind}=await import('./rig.js')
  const {eyeLayers}=await import('./eyes.js')
  const {bodyLayers}=await import('./body.js')
  const {mouthLayers,vowels}=await import('./mouth.js')
  const {profile}=await import('./views.js')
  const {loadPlates}=await import('./plates.js')
  const a=side==='front'?avatars[index]:profile(avatars[index],side)
  const img=new Image()
  img.src=a.src
  await img.decode()
  const plates=side==='front'?await loadPlates(img,a):undefined
  const {width,height}=img
  const {bones}=bind(a,width,height)
  const canvas=document.createElement('canvas')
  canvas.width=width;canvas.height=height
  const ctx=canvas.getContext('2d',{willReadFrequently:true})
  function measure(check){
    ctx.clearRect(0,0,width,height)
    ctx.drawImage(check,0,0)
    const pixels=ctx.getImageData(0,0,width,height).data
    let left=width,top=height,right=0,bottom=0,count=0,maxAlpha=0
    for(let y=0,k=3;y<height;y++)for(let x=0;x<width;x++,k+=4){
      const alpha=pixels[k]
      if(!alpha)continue
      left=Math.min(left,x);top=Math.min(top,y)
      right=Math.max(right,x+1);bottom=Math.max(bottom,y+1)
      maxAlpha=Math.max(maxAlpha,alpha)
      count++
    }
    return {decoded:true,alphaPixels:count,maxAlpha,bounds:count?[left,top,right,bottom]:null}
  }
  const source=measure(img)
  if(!source.alphaPixels || source.alphaPixels===width*height)throw Error(a.src+' alpha')
  const layers=[]
  for(const [group,make] of [['body',()=>bodyLayers(img,a,plates)],['eyes',eyeLayers],['mouth',mouthLayers]]){
    const batch=await Promise.all(Object.entries(make(img,a)).map(async ([name,layer])=>{
      const encoded=layer.toDataURL('image/png')
      layer.width=0
      const check=new Image()
      check.src=encoded
      await check.decode()
      if(check.width!==width || check.height!==height)throw Error(name+' size mismatch')
      return {group,name,file:group+'/'+name+'.png',png:encoded.split(',')[1],...measure(check)}
    }))
    layers.push(...batch)
  }
  return {avatar:a,width,height,bones,vowels,layers,source}
}"""


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


async def view(page, index, side):
    result = await page.evaluate(EXPORT, [index, side])
    groups = GROUPS if side == "front" else PROFILE_GROUPS
    expected = {f"{group}/{name}.png" for group, names in groups.items() for name in names}
    clipped = {}
    occluded = []
    if side != "front":
        clipped = {item["name"]: item["alphaPixels"] for item in result["layers"]
                   if item["group"] == "body" and item["alphaPixels"] == 0}
        occluded = list(clipped)
        expected -= {f"body/{name}.png" for name in occluded}
        result["layers"] = [item for item in result["layers"] if item["name"] not in occluded]
        result["source"]["file"] = "original.png"
    layers = result["layers"]
    found = {item["file"] for item in layers}
    missing = sorted(expected - found)
    extra = sorted(found - expected)
    empty = [item["name"] for item in layers if not item["alphaPixels"]]
    opaque = [item["name"] for item in layers
              if item["alphaPixels"] == result["width"] * result["height"]]
    valid = not (missing or extra or empty or opaque) and len(layers) == len(expected)
    base = [name for name in groups["body"] if name not in occluded]
    eyes = {facing: {"open": [n for n in EYES if n.startswith("eye"+facing) and not n.endswith("closed")],
                     "closed": ["eye"+facing+"_skin", "eye"+facing+"_closed"]} for facing in "LR"}
    order = base.copy()
    if side == "front":
        insertion = order.index("hairCrown")
        order[insertion:insertion] = eyes["L"]["open"] + eyes["R"]["open"] + ["mouthNeutral"]
        instructions = ("Stack defaultStack back to front. The blank face requires both eye sets and a mouth. "
                        "Swap the open set for the closed set of either eye, or replace mouthNeutral "
                        "with one vowel or the five A components. Keep features between browR and hairCrown.")
    else:
        instructions = ("Stack defaultStack back to front or use original.png. This angle retains the "
                        "source facial features. Eye and mouth layers are optional registered alternatives.")
    for layer in layers:
        name = layer["name"]
        layer["defaultIndex"] = order.index(name) if name in order else None
    result.update({
        "id": index+1,
        "coordinates": "Full canvas pixels, origin top left. Bounds are [left,top,rightExclusive,bottomExclusive]. L/R from viewer.",
        "placement": {"x": 0, "y": 0, "scale": 1},
        "instructions": instructions, "defaultStack": order,
        "view": side, "occluded": occluded, "occludedPixels": clipped,
        "base": base, "eyes": eyes,
        "mouthComponentsA": LIPS,
        "mouthAlternatives": MOUTH[len(LIPS):],
    })
    report = {"missing": missing, "extra": extra, "empty": empty, "opaque": opaque,
              "occluded": occluded, "occludedPixels": clipped, "valid": valid, "sourceAlpha": result["source"]["alphaPixels"],
              "layers": {item["name"]: item["alphaPixels"] for item in layers},
              "decoded": sum(item["decoded"] for item in layers) + int(side != "front")}
    return result, report


async def pack(page, index, directory):
    filename = f"{index + 1:03d}.zip"
    tmp = directory / (filename + ".tmp")
    reports = {}
    expected = set()
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        for side in ("front", "left", "right"):
            result, reports[side] = await view(page, index, side)
            prefix = "" if side == "front" else side + "/"
            if side == "front":
                name = result["avatar"]["name"]
                result["profiles"] = {"left": "left/manifest.json", "right": "right/manifest.json"}
            else:
                path = prefix + "original.png"
                expected.add(path)
                archive.writestr(path, (ROOT / result["avatar"]["src"]).read_bytes())
            for layer in result["layers"]:
                path = prefix + layer["file"]
                expected.add(path)
                archive.writestr(path, b64decode(layer.pop("png"), validate=True))
            expected.add(prefix + "manifest.json")
            archive.writestr(prefix + "manifest.json", json.dumps(result, ensure_ascii=False, indent=2))
    with ZipFile(tmp) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != expected:
            raise ValueError("ZIP validation failed")
    valid = all(row["valid"] for row in reports.values())
    if valid:
        tmp.replace(directory / filename)
    else:
        tmp.unlink()
    return {"id": index+1, "name": name, "file": filename if valid else None,
            "bytes": (directory / filename).stat().st_size if valid else 0,
            "valid": valid, "views": reports, "decoded": sum(row["decoded"] for row in reports.values())}


async def generate(directory):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=which("chromium"),
                                           args=["--disable-accelerated-2d-canvas"])
        pages = await asyncio.gather(*(browser.new_page() for _ in range(2)))
        await asyncio.gather(*(page.goto("http://127.0.0.1:8836/NOTICE.md") for page in pages))
        count = await pages[0].evaluate("async ()=>(await import('./avatars.js')).avatars.length")
        entries = []
        pending = iter(range(count))

        async def worker(page):
            for index in pending:
                try:
                    row = await pack(page, index, directory)
                except Exception as exc:
                    row = {"id": index+1, "valid": False, "error": str(exc)}
                entries.append(row)
                if not row["valid"] or len(entries) % 10 == 0:
                    print(len(entries), row if not row["valid"] else "OK", flush=True)

        await asyncio.gather(*(worker(page) for page in pages))
        await browser.close()
    return sorted(entries, key=lambda item: item["id"])


def export(directory):
    directory.mkdir(exist_ok=True, parents=True)
    handler = partial(Handler, directory=str(ROOT))
    with ThreadingHTTPServer(("127.0.0.1", 8836), handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            entries = asyncio.run(generate(directory))
        finally:
            server.shutdown()
    summary = {"characters": len(entries), "valid": sum(item["valid"] for item in entries),
               "decoded": sum(item.get("decoded", 0) for item in entries),
               "bytes": sum(item.get("bytes", 0) for item in entries)}
    summary["occluded"] = sum(len(view["occluded"]) for row in entries for view in row.get("views", {}).values())
    report = {**summary, "layerValues": "Decoded PNG pixels with alpha > 0",
              "occlusionRule": "Omit profile body regions with zero visible pixels", "expected": GROUPS,
              "profileExpected": PROFILE_GROUPS,
              "packs": entries}
    (directory / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(summary)
    if not entries or summary["valid"] != len(entries):
        raise SystemExit("Layer validation failed. See report.json.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=ROOT / "packs")
    export(parser.parse_args().directory.resolve())
