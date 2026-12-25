"""Local, low-quality test renders of a 3D film plan on this PC, in either engine (owner, 2026-12-24: "2 seperate
flows in local one to test on eevee with proper lighting so it dont go dark while we test and a seperate cycles flow
... to be able to test both in eevee and cycles in local in low quality").

  eevee   fast (~0.3 s a frame): motion, staging, collisions, camera. Lit with a stand-in for Cycles' bounce light
          (kit.eevee_bounce), so it is about as bright as the final video, not darker.
  cycles  the cloud's own engine at low samples (~1.5 s a frame): the real final look, lighting and materials.

The PC is kept safe: Blender gets 8 of the 16 threads and below-normal priority, and a watchdog stops it if the GPU
reaches 85 C.

  python tools/film_local.py PLAN.json --engine eevee --frames 402-716 [--frames 1059-1095 ...] --out clip.mp4
  python tools/film_local.py PLAN.json --engine cycles --stills 200,500,900 --out sheet.jpg
  --reuse    skip the build when this engine's .blend for the plan already exists
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLENDER = os.environ.get("BLENDER", r"C:\Program Files\Blender Foundation\Blender 4.1\blender.exe")
FFMPEG = os.environ.get("FFMPEG", r"D:\CODE\Python\Projects\YTAuto\wavecraft\ffmpeg\ffmpeg.exe")
THREADS = 8
HOT_C = 85
WARM_C = 70            # long renders go in chunks; past this the GPU cools down between them...
COOL_C = 65            # ...until it is back under this (a full film reached 86 C inside one chunk, 2026-12-25)
CHUNK = 100            # frames per chunk (a full film peaked at 84 C in one go, 2026-12-24)
SIZE = "360x640"
SAMPLES = {"eevee": 8, "cycles": 8}

RENDER_PY = r'''
import bpy, sys
a = sys.argv[sys.argv.index("--") + 1:]
sc = bpy.context.scene
w, h = (int(v) for v in a[1].split("x"))
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
sc.render.image_settings.file_format = "PNG"
if a[2] == "frames":
    for k, rng in enumerate(a[3:]):
        s, e = (int(v) for v in rng.split("-"))
        sc.frame_start, sc.frame_end = s, e
        sc.render.filepath = f"{a[0]}/seg{k}_"
        bpy.ops.render.render(animation=True)
else:
    for f in a[3:]:
        sc.frame_set(int(f))
        sc.render.filepath = f"{a[0]}/still_{int(f):04d}.png"
        bpy.ops.render.render(write_still=True)
'''


def gpu_temp():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
        return int(out[0]) if out else None
    except Exception:
        return None


class Watchdog(threading.Thread):
    """Every 15 s: Blender to below-normal priority, log the GPU temperature, stop Blender at HOT_C."""

    def __init__(self, log):
        super().__init__(daemon=True)
        self.log, self.stop, self.peak, self.tripped = log, threading.Event(), 0, False

    def run(self):
        while not self.stop.wait(15):
            if os.name == "nt":
                subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-Process blender -ErrorAction SilentlyContinue | ForEach-Object "
                                "{ $_.PriorityClass = 'BelowNormal' }"], capture_output=True)
            t = gpu_temp()
            if t is None:
                continue
            self.peak = max(self.peak, t)
            with open(self.log, "a") as fh:
                fh.write(f"{time.strftime('%H:%M:%S')} gpu {t}C\n")
            if t >= HOT_C:
                self.tripped = True
                subprocess.run(["taskkill", "/IM", "blender.exe", "/F"] if os.name == "nt" else ["pkill", "blender"],
                               capture_output=True)


FONT = r"C\:/Windows/Fonts/arialbd.ttf"


def _esc(text):
    return str(text).replace("\\", "").replace("'", "\u2019").replace(":", "\\:").replace("%", "\\%")


def overlay_labels(raw, out, cues_path, ranges, size):
    """Speech bubbles and tags are drawn over the finished video in the cloud (build.screen_labels -> Reel), so a
    local preview never showed them (owner, 2026-12-24: "Cant see the I panicked chat bubble"). The same data is
    drawn here: each label in short steps, following where it is on screen."""
    try:
        labels = json.load(open(cues_path, encoding="utf-8")).get("labels") or []
    except Exception:
        labels = []
    w, h = (int(v) for v in size.split("x"))
    spans, off = [], 0.0                         # where each rendered range sits in this clip's own time
    for rng in ranges:
        a_, z_ = (int(v) for v in rng.split("-"))
        spans.append((a_ / 30.0, z_ / 30.0, off))
        off += (z_ - a_ + 1) / 30.0
    draws = []
    for lab in labels:
        pts = lab.get("pts") or []
        for i in range(0, len(pts), 3):          # ~0.2 s steps, each at its own average spot
            chunk = pts[i:i + 3]
            t0, t1 = chunk[0][0], chunk[-1][0] + 2 / 30.0
            x = sum(p[1] for p in chunk) / len(chunk)
            y = sum(p[2] for p in chunk) / len(chunk)
            for a_, z_, o in spans:
                if t1 < a_ or t0 > z_ + 1 / 30.0:
                    continue
                c0, c1 = max(t0, a_) - a_ + o, min(t1, z_ + 1 / 30.0) - a_ + o
                draws.append(f"drawtext=fontfile='{FONT}':text='{_esc(lab['text'])}':fontsize={int(h * 0.032)}:"
                             f"fontcolor=0x0f172a:box=1:boxcolor=white@0.93:boxborderw={int(h * 0.012)}:"
                             f"x={x * w:.0f}-text_w/2:y={y * h:.0f}-text_h/2:enable='between(t,{c0:.3f},{c1:.3f})'")
    if not draws:
        shutil.copy(raw, out)
        return
    script = os.path.join(os.path.dirname(raw), "labels.txt")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(",\n".join(draws))
    r = subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-i", raw, "-filter_script:v", script, "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-crf", "20", out])
    if r.returncode:
        print("labels could not be drawn; the clip is without them")
        shutil.copy(raw, out)


def blender(args, log):
    with open(log, "w", encoding="utf-8", errors="replace") as fh:
        return subprocess.run([BLENDER, "-b", "-t", str(THREADS), *args], stdout=fh, stderr=subprocess.STDOUT,
                              cwd=ROOT).returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    ap.add_argument("--frames", action="append", default=[], help="a-b, repeatable: rendered as one clip")
    ap.add_argument("--stills", default="", help="comma frames: one PNG each, plus a contact sheet")
    ap.add_argument("--out", required=True, help=".mp4 for frames, .jpg sheet for stills")
    ap.add_argument("--size", default=SIZE)
    ap.add_argument("--bounce", default="auto", help="eevee only: bounce-light stand-in factor, or 'off'")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--resume", action="store_true", help="keep frames already rendered and skip them")
    a = ap.parse_args()
    if not a.frames and not a.stills:
        sys.exit("give --frames and/or --stills")
    plan = os.path.abspath(a.plan)
    work = os.path.splitext(plan)[0] + f".local-{a.engine}"
    os.makedirs(work, exist_ok=True)
    blend = os.path.join(work, "film.blend")
    temps = os.path.join(work, "temps.log")
    dog = Watchdog(temps)
    dog.start()
    t0 = time.time()
    try:
        if not (a.reuse and os.path.exists(blend)):
            if os.path.exists(blend):
                os.remove(blend)                         # a failed build must never leave an old film behind
            build = ["--factory-startup", "-P", os.path.join("video", "three_d", "build.py"), "--", plan,
                     os.path.join(work, "film.mp4"), "--size", a.size, "--samples", str(SAMPLES[a.engine]),
                     "--engine", a.engine, "--quality", "fast", "--fps", "30", "--build-only"]
            if a.engine == "eevee" and a.bounce != "off":
                build += ["--bounce", a.bounce]
            rc = blender(build, os.path.join(work, "build.log"))
            if rc or not os.path.exists(blend):
                sys.exit(f"build failed ({rc}): see {os.path.join(work, 'build.log')}")
            print(f"built in {time.time() - t0:.0f}s")
        frames_dir = os.path.join(work, "frames")
        if not a.resume:
            shutil.rmtree(frames_dir, ignore_errors=True)
        os.makedirs(frames_dir, exist_ok=True)
        script = os.path.join(work, "render_local.py")
        with open(script, "w") as fh:
            fh.write(RENDER_PY)
        t1 = time.time()
        if a.frames:
            for k, rng in enumerate(a.frames):           # each range in chunks, cooling down when warm
                lo_, hi_ = (int(v) for v in rng.split("-"))
                for c0 in range(lo_, hi_ + 1, CHUNK):
                    c1 = min(hi_, c0 + CHUNK - 1)
                    if a.resume and all(os.path.exists(os.path.join(frames_dir, f"seg{k}_{f:04d}.png"))
                                        for f in range(c0, c1 + 1)):
                        continue                         # already rendered before a stop
                    t = gpu_temp()
                    if t is not None and t >= WARM_C:
                        while t is not None and t > COOL_C:
                            print(f"  GPU {t}C: cooling down before frames {c0}-{c1}")
                            time.sleep(30)
                            t = gpu_temp()
                    blender([blend, "-P", script, "--", frames_dir, a.size, "frames", f"{c0}-{c1}"],
                            os.path.join(work, "render.log"))
                    if dog.tripped:
                        sys.exit(f"stopped: GPU reached {HOT_C}C")
                    for f in range(c0, c1 + 1):          # chunk files are seg0_*; name them for this range
                        src = os.path.join(frames_dir, f"seg0_{f:04d}.png")
                        if k and os.path.exists(src):
                            os.replace(src, os.path.join(frames_dir, f"seg{k}_{f:04d}.png"))
            lst = os.path.join(work, "list.txt")
            parts = []
            for k, rng in enumerate(a.frames):
                first = int(rng.split("-")[0])
                seg = os.path.join(work, f"seg{k}.mp4")
                subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-framerate", "30", "-start_number", str(first),
                                "-i", os.path.join(frames_dir, f"seg{k}_%04d.png"), "-c:v", "libx264",
                                "-pix_fmt", "yuv420p", "-crf", "20", seg], check=True)
                parts.append(seg)
            with open(lst, "w") as fh:
                fh.writelines(f"file '{p}'\n" for p in parts)
            raw = os.path.join(work, "raw.mp4")
            subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
                            raw], check=True)
            overlay_labels(raw, a.out, os.path.join(work, "film.cues.json"), a.frames, a.size)
        if a.stills:
            fr = [f.strip() for f in a.stills.split(",") if f.strip()]
            rc = blender([blend, "-P", script, "--", frames_dir, a.size, "stills", *fr],
                         os.path.join(work, "render.log"))
            if dog.tripped:
                sys.exit(f"stopped: GPU reached {HOT_C}C")
            ins = []
            for f in fr:
                ins += ["-i", os.path.join(frames_dir, f"still_{int(f):04d}.png")]
            sheet = a.out if a.out.lower().endswith((".jpg", ".png")) and not a.frames else \
                os.path.splitext(a.out)[0] + ".jpg"
            subprocess.run([FFMPEG, "-loglevel", "error", "-y", *ins, "-filter_complex",
                            f"{''.join(f'[{i}]' for i in range(len(fr)))}hstack={len(fr)}" if len(fr) > 1 else "null",
                            sheet], check=True)
        print(f"rendered in {time.time() - t1:.0f}s; GPU peak {dog.peak}C -> {a.out}")
    finally:
        dog.stop.set()


if __name__ == "__main__":
    main()
