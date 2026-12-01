"""The only program a tester runs: drives the sandboxed app like a person, and inspects output PDFs."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

WORK = Path(__file__).resolve().parent
C = json.loads((WORK / "driver.json").read_text())
FILES = Path(C["files"])
HELP = """restart [file ...]     (re)start the app, optionally opening files (paths inside files/; * matches names)
shot NAME              save a screenshot; prints its path - look at it with your image viewing tool
click X Y | dclick X Y | rclick X Y | move X Y | drag X1 Y1 X2 Y2
key KEYS ...           e.g. key ctrl+o   key Tab Tab space   key alt+Right
type TEXT              types text into the focused field
wait SECONDS
resize W H             resize the app window
ls [dir]               list files/ (sizes in bytes, permissions)
pdfinfo FILE           pages, page size in mm and height/width of each page, stored image size and compression
render FILE PAGE NAME  save one page of a PDF as a PNG to look at
sha FILE               fingerprint of a file (to see whether it changed)
status                 is the app running, its memory, CPU time, and its error output
opened                 what the app asked the system to open"""


def xdo(*args):
    return subprocess.run([C["xdotool"], *map(str, args)], env=C["xenv"], capture_output=True, text=True).stdout.strip()


def inside(name):
    if "*" in name:  # names a tester's shell rules would not let it type
        name = next(iter(sorted(FILES.glob(name))), None) or sys.exit("nothing matches")
    path = Path(os.path.abspath(FILES / name))
    # Checked before links are followed: the fixtures contain links on purpose.
    if FILES != path and FILES not in path.parents:
        sys.exit("only paths inside files/ are allowed")
    return path


def alive():
    try:
        pid = int((WORK / "app.pid").read_text())
        return pid if f"HOME={WORK}/home".encode() in Path(f"/proc/{pid}/environ").read_bytes() else None
    except (OSError, ValueError):
        return None


def main(cmd="help", *a):
    out = WORK / "shots"
    out.mkdir(exist_ok=True)
    if cmd == "restart":
        if alive():
            os.killpg(alive(), signal.SIGKILL)
            time.sleep(1)
        files = [str(m) for name in a for m in (sorted(FILES.glob(name)) if "*" in name else [inside(name)])]
        with open(WORK / "app.log", "ab") as log:
            # A memory ceiling, so a hostile file cannot take the machine down with it.
            pid = subprocess.Popen(["prlimit", f"--as={4 * 2**30}", C["python"], str(WORK / "app/main.py"), *files], cwd=FILES,
                                   env=C["env"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True).pid
        (WORK / "app.pid").write_text(str(pid))
        time.sleep(5)
        xdo("search", "--name", "PDF Enhancer", "windowactivate", "--sync")
        print("running" if alive() else "the app exited; see status")
    elif cmd == "shot":
        from PIL import ImageGrab
        path = out / f"{Path(a[0]).stem}.png"
        ImageGrab.grab(xdisplay=C["display"]).save(path)
        print(path)
    elif cmd in ("click", "dclick", "rclick"):
        xdo("mousemove", a[0], a[1], "click", *(["--repeat", 2, "--delay", 60] if cmd == "dclick" else []), 3 if cmd == "rclick" else 1)
    elif cmd == "move":
        xdo("mousemove", *a)
    elif cmd == "drag":
        xdo("mousemove", a[0], a[1], "mousedown", 1, "mousemove", a[2], a[3], "mouseup", 1)
    elif cmd == "key":
        for k in a:
            xdo("key", "--clearmodifiers", k)
            time.sleep(.15)
    elif cmd == "type":
        xdo("type", "--delay", 20, " ".join(a))
    elif cmd == "wait":
        time.sleep(min(float(a[0]), 60))
    elif cmd == "resize":
        xdo("search", "--name", "PDF Enhancer", "windowsize", *a)
    elif cmd == "ls":
        for p in sorted(inside(a[0] if a else ".").iterdir()):
            s = p.lstat()
            print(oct(s.st_mode)[-3:], s.st_size, p.name + ("/" if p.is_dir() else ""))
    elif cmd in ("pdfinfo", "render"):
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(inside(a[0]))
        if cmd == "render":
            path = out / f"{Path(a[2]).stem}.png"
            doc[int(a[1]) - 1].render(scale=1).to_pil().save(path)
            print(path)
        else:
            print(len(doc), "pages,", inside(a[0]).stat().st_size, "bytes")
            for n, page in enumerate(doc, 1):
                w, h = (s * 25.4 / 72 for s in page.get_size())
                images = [(o.get_px_size(), o.get_filters()) for o in page.get_objects() if o.type == 3]
                print(f"page {n}: {w:.1f} x {h:.1f} mm, height/width {h / w:.4f}, images {images}")
    elif cmd == "sha":
        import hashlib
        print(hashlib.sha256(inside(a[0]).read_bytes()).hexdigest())
    elif cmd == "status":
        pid = alive()
        print("running" if pid else "NOT RUNNING")
        if pid:
            print([line for line in Path(f"/proc/{pid}/status").read_text().splitlines() if line.startswith(("VmRSS", "VmHWM", "Threads"))])
        print("error output:", (WORK / "app.log").read_text()[-3000:] or "none")
    elif cmd == "opened":
        print((WORK / "opened.log").read_text() if (WORK / "opened.log").exists() else "nothing")
    else:
        print(HELP)


main(*sys.argv[1:])
