"""
Generate render/package-lock.json in the cloud, so the renderer's npm
packages are pinned to exact versions (and hashes) without installing
anything on the PC. Re-run only when render/package.json changes.

    modal run tools/lock_render.py
"""
import os

import modal

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = modal.App("omnitek-lock")
image = modal.Image.from_registry("node:20-bookworm-slim", add_python="3.12")


@app.function(image=image, timeout=900)
def lock(package_json: str) -> str:
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "package.json"), "w") as fh:
            fh.write(package_json)
        # --package-lock-only: resolve and pin versions without installing or
        # running any package's install scripts.
        subprocess.run(["npm", "install", "--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund"],
                       cwd=tmp, check=True)
        with open(os.path.join(tmp, "package-lock.json")) as fh:
            return fh.read()


@app.function(image=image, timeout=600)
def missing_icons(package_json: str, names: list[str]) -> list[str]:
    """Icon names (script/scenes.py ICONS) that the locked lucide-react doesn't have."""
    import json
    import subprocess
    import tempfile

    version = json.loads(package_json)["dependencies"]["lucide-react"]
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["npm", "install", f"lucide-react@{version}", "--ignore-scripts", "--no-audit", "--no-fund",
                        "--no-save", "--omit=peer", "--legacy-peer-deps"], cwd=tmp, check=True, capture_output=True)
        nodes = os.path.join(tmp, "node_modules", "lucide-react", "dist", "esm", "icons")
        have = {f[:-3] for f in os.listdir(nodes) if f.endswith(".js")}
    return [n for n in names if n not in have]


@app.local_entrypoint()
def main():
    with open(os.path.join(HERE, "render", "package.json"), encoding="utf-8") as fh:
        text = lock.remote(fh.read())
    with open(os.path.join(HERE, "render", "package-lock.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    import json
    pkgs = json.loads(text)["packages"]
    import sys
    sys.path.insert(0, HERE)
    from script.scenes import ICONS
    gone = missing_icons.remote(open(os.path.join(HERE, "render", "package.json"), encoding="utf-8").read(), ICONS)
    print(f"Icons missing from lucide-react: {gone or 'none'}")
    print(f"Locked {len(pkgs) - 1} packages. remotion = {pkgs['node_modules/remotion']['version']}, "
          f"react = {pkgs['node_modules/react']['version']}, lucide = {pkgs['node_modules/lucide-react']['version']}")
