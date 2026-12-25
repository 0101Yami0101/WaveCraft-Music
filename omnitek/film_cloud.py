"""3D film rendering on Modal (experiment): the official Blender 4.1.1 build, checksum-checked.

Two stages, so the expensive GPU time is spent only on drawing frames:
  1. build  (CPU only): the film plan -> a saved Blender scene (.blend), via video/three_d/build.py --build-only
  2. render (L4 GPUs, side by side): each container renders one chunk of frames from that scene
  3. join   (CPU): the chunks become one video, saved on the Volume and returned

    modal run film_cloud.py --plan plan.json --out film.mp4 [--engine eevee|cycles] [--chunks 1] [--size 540x960]

Defaults are the cost-saving ones (540x960, 8 samples, light fog/shadows, one GPU): the final step upscales.
    modal run film_cloud.py::check          # what Blender sees on the cloud GPU (no render)

Eevee is pinned to NVIDIA's EGL driver (Mesa's software one is installed too and would be far slower).
No secrets in any of these containers: they get the plan as data and return a video."""
import os

import modal

# Cloud names: OMNITEK_NS=<name> deploys under neutral names in another workspace (e.g. yami, yami-data, yami-film);
# the same OMNITEK_NS sits in every secret there, so containers resolve the same names. Unset: the usual names.
_NS = os.environ.get("OMNITEK_NS", "").strip()
_NS_MAP = {"ytauto": "base", "ytauto-social": "social", "film-assets": "assets"}


def _n(name: str) -> str:
    if not _NS:
        return name
    return f"{_NS}-{_NS_MAP[name]}" if name in _NS_MAP else name.replace("omnitek", _NS, 1)


BLENDER = "blender-4.1.1-linux-x64"
SHA256 = "ab2ea3fe991601a5e6bd2cda786ecaa919c0b39e0550e59978b5d40270c260d3"
NVIDIA_EGL = "/usr/share/glvnd/egl_vendor.d/10_nvidia.json"

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("wget", "xz-utils", "ffmpeg", "libx11-6", "libxi6", "libxxf86vm1", "libxfixes3", "libxrender1",
                 "libxkbcommon0", "libsm6", "libgl1", "libegl1", "libglvnd0", "libxext6")
    .run_commands(
        f"wget -q https://download.blender.org/release/Blender4.1/{BLENDER}.tar.xz -O /tmp/b.tar.xz",
        f"echo '{SHA256}  /tmp/b.tar.xz' | sha256sum -c -",
        "tar -xf /tmp/b.tar.xz -C /opt && rm /tmp/b.tar.xz",
        f"ln -s /opt/{BLENDER}/blender /usr/local/bin/blender",
        # the real Earth for globes (NASA Blue Marble, public domain, via Wikimedia Commons; NASA's own server
        # refused connections): a missing file only means a stylised planet
        "wget -q -U 'Mozilla/5.0 (compatible; film-render)' -O /root/earth.jpg 'https://upload.wikimedia.org/"
        "wikipedia/commons/thumb/9/91/Land_shallow_topo_2048.jpg/1920px-Land_shallow_topo_2048.jpg' || true",
    )
    .env({"OMNITEK_FILM_ENGINE": os.environ.get("OMNITEK_FILM_ENGINE", "eevee"),   # this workspace's renderer
          "OMNITEK_CYCLES_PERSIST": os.environ.get("OMNITEK_CYCLES_PERSIST", "1"),
          "NVIDIA_DRIVER_CAPABILITIES": "all",               # graphics (EGL) as well as compute
          "__EGL_VENDOR_LIBRARY_FILENAMES": NVIDIA_EGL})       # never fall back to Mesa's software renderer
    .add_local_dir("video/three_d", "/root/three_d")
)
app = modal.App(os.environ.get("OMNITEK_FILM_APP", _n("omnitek-film")), image=image)   # a test copy: omnitek-film-test
volume = modal.Volume.from_name(_n("omnitek-data"))

# Cycles' GPU choice is a user preference, not saved in the .blend: set it in every render container.
_CYCLES_GPU = """
import bpy
p = bpy.context.preferences.addons["cycles"].preferences
for kind in ("OPTIX", "CUDA"):
    p.compute_device_type = kind
    p.get_devices()
    for d in p.devices:
        d.use = d.type == kind
    if any(d.use for d in p.devices):
        break
bpy.context.scene.cycles.device = "GPU"
"""


def _frame_times(log: str) -> list[float]:
    """Seconds per frame, from Blender's 'Fra:N ... | Time:MM:SS.ss' lines (the last one per frame)."""
    import re
    last = {}
    for m in re.finditer(r"Fra:(\d+) .*?Time:(\d+):(\d+\.\d+)", log):
        last[int(m.group(1))] = int(m.group(2)) * 60 + float(m.group(3))
    return list(last.values())


@app.function(cpu=8.0, memory=16384, timeout=1800, volumes={"/data": volume})     # /data/assets: downloaded models
def build_scene(plan_json: str, size: str, samples: int, engine: str, quality: str = "fast", fps: int = 24) -> dict:
    """Stage 1: the plan -> a saved scene + its sound cues. CPU only (building needs no GPU)."""
    import json
    import subprocess
    import time
    from pathlib import Path

    Path("/tmp/plan.json").write_text(plan_json, encoding="utf-8")
    t = time.time()
    r = subprocess.run(["blender", "-b", "--factory-startup", "-P", "/root/three_d/build.py", "--", "/tmp/plan.json",
                        "/tmp/film.mp4", "--size", size, "--samples", str(samples), "--engine", engine, "--quality", quality,
                        "--fps", str(fps), "--build-only"],
                       capture_output=True, text=True, timeout=1700)
    blend = Path("/tmp/film.blend")
    if not blend.is_file():
        raise RuntimeError("build failed:\n" + (r.stdout + r.stderr)[-3000:])
    failed = [l for l in r.stdout.splitlines() if l.startswith("BEAT FAILED")]
    for l in r.stdout.splitlines():            # how each downloaded model came in (faces, scale, kept its texture?)
        if l.startswith(("ASSET", "INSIDE", "SEPARATED", "UNSTUCK")):
            print("  " + l)
    notes = [l for l in r.stdout.splitlines() if l.startswith(("ASSET", "INSIDE", "SEPARATED", "UNSTUCK"))]
    return {"notes": notes, "blend": blend.read_bytes(), "cues": json.loads(Path("/tmp/film.cues.json").read_text()),
            "seconds": round(time.time() - t, 1), "failed": failed,
            "frames": next((int(l.split()[1]) for l in r.stdout.splitlines() if l.startswith("FRAMES ")), 0)}



@app.function(gpu="L4", cpu=8.0, memory=16384, timeout=3600)
def render_chunk(blend: bytes, first: int, last: int, engine: str) -> dict:
    """Stage 2: frames first..last of the saved scene, on one GPU."""
    import statistics
    import subprocess
    import time
    from pathlib import Path

    Path("/tmp/film.blend").write_bytes(blend)
    Path("/tmp/gpu.py").write_text(_CYCLES_GPU if engine == "cycles" else "")
    expr = ("import bpy; s=bpy.context.scene; s.render.filepath='/tmp/chunk.mp4'; "
            "s.render.use_file_extension=False; "
            f"s.render.use_persistent_data = s.render.use_persistent_data and {os.environ.get('OMNITEK_CYCLES_PERSIST', '1') == '1'}")
    t = time.time()
    r = subprocess.run(["blender", "-b", "/tmp/film.blend", "--python", "/tmp/gpu.py", "--python-expr", expr,
                        "-s", str(first), "-e", str(last), "-a"], capture_output=True, text=True, timeout=3500)
    log = r.stdout + r.stderr
    times = _frame_times(log)
    video = next(iter(sorted(Path("/tmp").glob("chunk*.mp4"))), None)
    # a Blender crash mid-render leaves a cut-off mp4 (no index): that chunk failed, with Blender's log as the reason
    if video and (r.returncode != 0 or subprocess.run(["ffprobe", "-v", "error", str(video)]).returncode != 0):
        log = f"blender exit {r.returncode}, unreadable chunk video\n" + log
        video = None
    return {"video": video.read_bytes() if video else b"", "seconds": round(time.time() - t, 1),
            "frames": len(times), "per_frame": round(statistics.median(times), 3) if times else None,
            "first_frame": round(times[0], 2) if times else None,
            "error": "" if video else log[-3000:]}


@app.function(cpu=4.0, timeout=900, volumes={"/data": volume})
def join(chunks: list[bytes], name: str) -> bytes:
    """Stage 3: chunks -> one video, kept at renders/test/<name>.mp4 on the Volume."""
    import subprocess
    from pathlib import Path

    paths = []
    for i, c in enumerate(chunks):
        p = Path(f"/tmp/c{i}.mp4")
        p.write_bytes(c)
        paths.append(p)
    Path("/tmp/list.txt").write_text("".join(f"file '{p}'\n" for p in paths))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", "/tmp/list.txt",
                    "-c", "copy", "/tmp/film.mp4"], check=True)
    out = Path(f"/data/renders/test/{name}.mp4")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(Path("/tmp/film.mp4").read_bytes())
    volume.commit()
    return out.read_bytes()


@app.function(cpu=1.0, memory=2048, timeout=5400, volumes={"/data": volume})
def job(plan_json: str, name: str, engine: str = "auto", chunks: int = 1, size: str = "540x960", samples: int = 8,
        frames: str = "", quality: str = "fast", fps: int = 24) -> dict:
    """The whole render ON MODAL: build -> render -> join. The video, its cues and a report are saved on the Volume
    (renders/test/<name>.mp4 / .cues.json / .report.json), so a dropped connection on the PC stops nothing (owner,
    2026-12-17: "always run renders detached"). Start it with: modal run --detach film_cloud.py::start ..."""
    import json
    from pathlib import Path
    # auto: the renderer set when this film app was deployed. EEVEE where the GPU gives graphics (EGL); Cycles in a
    # workspace whose GPUs are compute-only (pankajkarjay, 2026-12-19: deploy with OMNITEK_FILM_ENGINE=cycles)
    if engine == "auto":
        engine = os.environ.get("OMNITEK_FILM_ENGINE", "eevee")
    if engine == "cycles" and samples < 12:
        samples = 12          # with the denoiser, 12 adaptive samples is clean at 540x960; fewer leaves blotches
    built = build_scene.remote(plan_json, size, samples, engine, quality, fps)
    total = built["frames"] or json.loads(plan_json)["timing"]["total_frames"]
    a, z = (int(v) for v in frames.split("-")) if frames else (1, total)
    step = -(-(z - a + 1) // chunks)
    spans = [(s, min(z, s + step - 1)) for s in range(a, z + 1, step)]
    results = list(render_chunk.starmap([(built["blend"], s, e, engine) for s, e in spans]))
    gpu_min = sum(r["seconds"] for r in results) / 60
    report = {"name": name, "build_seconds": built["seconds"], "failed_beats": built["failed"],
              "build_notes": built.get("notes", []),
              "chunks": [{"frames": f"{s}-{e}", "seconds": r["seconds"], "per_frame": r["per_frame"],
                          "error": r["error"]} for (s, e), r in zip(spans, results)],
              "gpu_minutes": round(gpu_min, 2), "cost_usd": round(gpu_min * 0.8 / 60, 3), "ok": False}
    folder = Path("/data/renders/test")
    folder.mkdir(parents=True, exist_ok=True)
    if all(r["video"] for r in results):
        join.remote([r["video"] for r in results], name)
        (folder / f"{name}.cues.json").write_text(json.dumps(built["cues"]))
        report["ok"] = True
    (folder / f"{name}.report.json").write_text(json.dumps(report, indent=1))
    volume.commit()
    return report


_CUTOUT = r"""
import json, sys
import bpy
from mathutils import Vector
shot = json.loads(open('/tmp/shot.json').read())
sc = bpy.context.scene
sc.frame_set(int(shot.get('frame', 1)))
keep = set(shot['only'])
for o in sc.objects:
    if o.type in ('MESH', 'CURVE', 'FONT', 'SURFACE', 'META', 'EMPTY'):
        if o.get('actor') not in keep:
            o.hide_render = True
            if o.animation_data and o.animation_data.action:
                for fc in [f for f in o.animation_data.action.fcurves if f.data_path == 'hide_render']:
                    o.animation_data.action.fcurves.remove(fc)
        else:
            o.hide_render = False
            if o.animation_data and o.animation_data.action:
                for fc in [f for f in o.animation_data.action.fcurves if f.data_path == 'hide_render']:
                    o.animation_data.action.fcurves.remove(fc)
cam = sc.camera
aim = bpy.data.objects.get('cam.aim')
for ob in (cam, aim, cam.data, cam.parent):
    if ob is not None and ob.animation_data:
        ob.animation_data_clear()
if cam.parent:
    cam.parent.location = (0, 0, 0)
cam.location, aim.location = Vector(shot['pos']), Vector(shot['at'])
cam.data.lens = float(shot.get('lens', 50))
cam.data.clip_start = 0.02
cam.data.dof.use_dof = False
sc.world.node_tree.nodes['Background'].inputs[1].default_value = float(shot.get('world', 0.6))
sc.render.film_transparent = True
sc.render.use_compositing = False          # the film's grade and glow would flatten the see-through background
sc.render.image_settings.file_format = 'PNG'
sc.render.image_settings.color_mode = 'RGBA'
sc.render.filepath = '/tmp/still.png'
sc.frame_set(int(shot.get('frame', 1)))
bpy.ops.render.render(write_still=True)
import numpy as np
img = bpy.data.images.load('/tmp/still.png')
w, h = img.size
px = np.empty(w * h * 4, dtype=np.float32)
img.pixels.foreach_get(px)
a = px.reshape(h, w, 4)[:, :, 3] > 0.05
ys, xs = np.nonzero(a)
box = [int(xs.min()), int(h - 1 - ys.max()), int(xs.max()), int(h - 1 - ys.min())] if len(xs) else [0, 0, w, h]
open('/tmp/bbox.json', 'w').write(json.dumps(box))    # where the thing is in the picture (x0, y0, x1, y1 from top-left)
"""


@app.function(gpu="L4", cpu=8.0, memory=16384, timeout=1800)
def render_cutouts(blend: bytes, shots: list[dict]) -> dict:
    """Each shot: only the named story things, on a transparent background, from a posed camera -> PNG bytes."""
    import json
    import subprocess
    from pathlib import Path

    Path("/tmp/film.blend").write_bytes(blend)
    Path("/tmp/cut.py").write_text(_CUTOUT)
    out = {}
    for sh in shots:
        Path("/tmp/shot.json").write_text(json.dumps(sh))
        Path("/tmp/still.png").unlink(missing_ok=True)
        r = subprocess.run(["blender", "-b", "/tmp/film.blend", "--python", "/tmp/cut.py"], capture_output=True,
                           text=True, timeout=1200)
        png = Path("/tmp/still.png")
        out[sh["name"]] = png.read_bytes() if png.is_file() else (r.stdout + r.stderr)[-2000:].encode()
        box = Path("/tmp/bbox.json")
        out[sh["name"] + ".box"] = box.read_bytes() if box.is_file() else b"[]"
        box.unlink(missing_ok=True)
    return out


@app.function(cpu=1.0, memory=2048, timeout=3600, volumes={"/data": volume})
def cutout_job(plan_json: str, name: str, size: str = "1080x1920", samples: int = 48) -> list[str]:
    """Thumbnail pieces ON MODAL: the plan's "cutouts" shots rendered alone on transparent backgrounds, saved as
    renders/test/<name>-<shot>.png on the Volume."""
    import json
    from pathlib import Path
    plan = json.loads(plan_json)
    # this workspace's own renderer (EEVEE can't run where the GPU has no graphics side: the thumbnails failed
    # there with "Couldn't find current GLX or EGL context", 2026-12-19)
    engine = os.environ.get("OMNITEK_FILM_ENGINE", "eevee")
    built = build_scene.remote(plan_json, size, samples if engine == "eevee" else min(samples, 32), engine, "best", 24)
    pngs = render_cutouts.remote(built["blend"], plan["cutouts"])
    folder = Path("/data/renders/test")
    folder.mkdir(parents=True, exist_ok=True)
    saved = []
    for shot, data in pngs.items():
        if shot.endswith(".box"):
            (folder / f"{name}-{shot[:-4]}.box.json").write_bytes(data)
            continue
        p = folder / (f"{name}-{shot}.png" if data[:4] == b"\x89PNG" else f"{name}-{shot}.error.txt")
        p.write_bytes(data)
        saved.append(str(p))
    volume.commit()
    return saved


@app.local_entrypoint()
def cutouts_start(plan: str, name: str, size: str = "1080x1920", samples: int = 48):
    """Hands the cut-out stills to Modal and returns (use --detach)."""
    from pathlib import Path
    call = cutout_job.spawn(Path(plan).read_text(encoding="utf-8"), name, size, samples)
    print(f"started cutouts {name}: {call.object_id} -> renders/test/{name}-*.png on the Volume")


@app.local_entrypoint()
def start(plan: str, name: str, engine: str = "auto", chunks: int = 1, size: str = "540x960", samples: int = 8,
          frames: str = "", quality: str = "fast", fps: int = 24):
    """Hands the whole render to Modal and returns. Use with --detach. Results land on the Volume (see job)."""
    from pathlib import Path
    call = job.spawn(Path(plan).read_text(encoding="utf-8"), name, engine, chunks, size, samples, frames, quality, fps)
    print(f"started {name}: {call.object_id} -> renders/test/{name}.mp4 / .cues.json / .report.json on the Volume")


@app.local_entrypoint()
def main(plan: str, out: str, engine: str = "eevee", chunks: int = 1, size: str = "540x960", samples: int = 8,
         frames: str = "", name: str = "film-3d", quality: str = "fast", fps: int = 24):
    import json
    from pathlib import Path

    text = Path(plan).read_text(encoding="utf-8")
    built = build_scene.remote(text, size, samples, engine, quality, fps)
    total = built["frames"] or json.loads(text)["timing"]["total_frames"]
    a, z = (int(v) for v in frames.split("-")) if frames else (1, total)
    print(f"build: {built['seconds']}s, scene {len(built['blend']) // 1024} KB, {len(built['failed'])} failed beats")
    step = -(-(z - a + 1) // chunks)
    spans = [(s, min(z, s + step - 1)) for s in range(a, z + 1, step)]
    results = list(render_chunk.starmap([(built["blend"], s, e, engine) for s, e in spans]))
    for (s, e), r in zip(spans, results):
        print(f"frames {s}-{e}: {r['seconds']}s total, {r['frames']} frames, median {r['per_frame']}s/frame "
              f"(first frame {r['first_frame']}s)" + (f"\n{r['error']}" if r["error"] else ""))
    if any(not r["video"] for r in results):
        raise SystemExit("a chunk failed; nothing joined")
    Path(out).write_bytes(join.remote([r["video"] for r in results], name))
    Path(out).with_suffix(".cues.json").write_text(json.dumps(built["cues"]))
    gpu_min = sum(r["seconds"] for r in results) / 60
    print(f"saved {out} (and renders/test/{name}.mp4 on the Volume); GPU time {gpu_min:.1f} min "
          f"~ ${gpu_min * 0.8 / 60:.2f} on L4")


_DIAG = r'''
import bpy
prefs = bpy.context.preferences.addons["cycles"].preferences
for kind in ("OPTIX", "CUDA"):
    try:
        prefs.compute_device_type = kind
        prefs.get_devices()
        print(kind, [(d.name, d.type) for d in prefs.devices])
    except Exception as e:
        print(kind, "error", e)
'''


@app.function(gpu="L4", timeout=240)
def diag() -> str:
    """What Blender sees on the cloud GPU (no render): the NVIDIA libraries, the EGL vendor, Cycles' devices."""
    import glob
    import os
    import subprocess
    out = [subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
                          capture_output=True, text=True).stdout.strip(),
           f"nvidia EGL libs: {[x for x in glob.glob('/usr/lib/x86_64-linux-gnu/*') if 'EGL_nvidia' in x]}",
           f"EGL vendor pinned: {os.environ.get('__EGL_VENDOR_LIBRARY_FILENAMES')}"]
    open("/tmp/d.py", "w").write(_DIAG)
    r = subprocess.run(["blender", "-b", "--factory-startup", "--python", "/tmp/d.py"], capture_output=True, text=True,
                       timeout=180)
    out += [l for l in r.stdout.splitlines() if l.startswith(("OPTIX", "CUDA"))]
    return "\n".join(out)


@app.local_entrypoint()
def check():
    print(diag.remote())
