"""Throwaway copy of the app on its own virtual display, for agy-scenario-swarm.

start --name ID --root DIR   prints one JSON line
stop  --workdir DIR          stops the processes it started and removes the folder

Needs Xvfb, openbox and xdotool. If they are not installed, PDFE_XROOT may name a folder where
their .deb files were unpacked; Xvfb then runs in a user namespace so that it finds xkbcomp.
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MARK = ".pdfe-sandbox"


def fixtures(d):
    sys.path.insert(0, str(REPO / "tests"))
    import numpy as np
    import pikepdf
    import pypdfium2 as pdfium
    from PIL import Image, ImageDraw
    from test_main import A4, LETTER, photo

    for sub in ("photos", "pdfs", "odd", "hostile", "out", "readonly"):
        (d / sub).mkdir(parents=True)
    for i, (tilt, pan, roll) in enumerate([(5, 0, 2), (15, 5, -4), (25, 0, 3), (30, 8, -2)], 1):
        photo(A4, tilt, pan, roll).save(d / f"photos/A4 page {i}.jpg", quality=92)
    for i, (tilt, pan, roll) in enumerate([(8, 0, -3), (22, 4, 4)], 1):
        photo(LETTER, tilt, pan, roll).save(d / f"photos/letter_{i}.jpg", quality=92)
    photo((297, 210), 15, 0, 3, size=(2000, 1500)).save(d / "photos/landscape A4.jpg")
    photo((140, 297), 10, 0, 2).save(d / "photos/till receipt.jpg")
    desk = photo(A4, 12, 0, 5)
    ImageDraw.Draw(desk).ellipse((20, 20, 260, 260), fill="white")
    desk.save(d / "photos/A4 with white cup.jpg")
    exif = Image.Exif()
    exif[0x0112] = 6
    photo(A4, 15, 0, 2).rotate(90, expand=True).save(d / "photos/A4 sideways phone (exif).jpg", exif=exif)

    def pdf(name, sizes):
        doc = pdfium.PdfDocument.new()
        for s in sizes:
            doc.new_page(*s)
        doc.save(str(d / name))
        doc.close()

    scans = [photo(A4, 15, 0, r) for r in (2, -5, 6)]
    scans[0].save(d / "pdfs/lecture_notes.pdf", save_all=True, append_images=scans[1:], resolution=150)
    pages = []
    for label, size in (("LETTER", (1700, 2200)), ("A5", (1166, 1654))):
        page = Image.new("RGB", size, "white")
        ImageDraw.Draw(page).text((200, 200), f"DIGITAL {label} PAGE", fill="black", font_size=80)
        ImageDraw.Draw(page).rectangle((200, 400, size[0] - 200, 420), fill="black")
        pages.append(page)
    pages[0].save(d / "pdfs/digital letter then A5.pdf", save_all=True, append_images=pages[1:], resolution=200)
    many = [Image.new("L", (850, 1100), 250) for _ in range(120)]
    for n, page in enumerate(many, 1):
        ImageDraw.Draw(page).text((100, 100), f"page {n}", fill=0, font_size=90)
    many[0].save(d / "pdfs/120 pages.pdf", save_all=True, append_images=many[1:], resolution=100)

    frames = []
    for n in (1, 2, 3):
        f = Image.new("RGB", (800, 1100), "white")
        ImageDraw.Draw(f).text((100, 100), f"FAX {n}", fill="black", font_size=120)
        frames.append(f)
    frames[0].save(d / "odd/three frames.tif", save_all=True, append_images=frames[1:])
    Image.fromarray(np.linspace(0, 65535, 600 * 800).reshape(800, 600).astype(np.uint16)).save(d / "odd/16bit grey.png")
    Image.new("RGBA", (600, 800), (0, 0, 0, 0)).save(d / "odd/transparent.png")
    frames[0].convert("CMYK").save(d / "odd/cmyk.jpg")
    Image.new("RGB", (1, 1), "white").save(d / "odd/one pixel.png")
    Image.new("RGB", (6000, 40), "grey").save(d / "odd/very wide.png")
    for name in ("{braces}.pdf", "with space & 'quote'.pdf", "-dash.pdf", "100%25.pdf", "ملف.pdf", "$HOME [x].pdf", "UPPER.PDF"):
        shutil.copy(d / "pdfs/lecture_notes.pdf", d / "odd" / name)
    (d / "odd/folder.pdf").mkdir()

    (d / "hostile/empty.pdf").write_bytes(b"")
    (d / "hostile/text.pdf").write_text("this is not a pdf")
    (d / "hostile/truncated.pdf").write_bytes((d / "pdfs/lecture_notes.pdf").read_bytes()[:4000])
    (d / "hostile/truncated.jpg").write_bytes((d / "photos/A4 page 1.jpg").read_bytes()[:9000])
    (d / "hostile/html.png").write_text("<script>alert(1)</script>")
    pdf("hostile/huge page.pdf", [(14400, 14400)])
    pdf("hostile/zero size.pdf", [(0, 0)])
    pdf("hostile/thin.pdf", [(1, 14400)])
    pdf("hostile/no pages.pdf", [])
    Image.new("1", (30000, 30000)).save(d / "hostile/bomb.png")
    with pikepdf.open(d / "pdfs/lecture_notes.pdf") as p:
        p.save(d / "hostile/password.pdf", encryption=pikepdf.Encryption(owner="o", user="u"))
    with pikepdf.open(d / "pdfs/lecture_notes.pdf") as p:
        p.Root.OpenAction = p.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS="app.alert('pwned')"))
        p.save(d / "hostile/javascript.pdf")
    os.symlink(d / "pdfs/lecture_notes.pdf", d / "hostile/link to lecture_notes.pdf")
    os.symlink(d / "nowhere.pdf", d / "hostile/dangling.pdf")
    shutil.copy(d / "pdfs/lecture_notes.pdf", d / "hostile/no permission.pdf")
    os.chmod(d / "hostile/no permission.pdf", 0)
    os.chmod(d / "readonly", 0o555)


def spawn(cmd, work, env, log):
    with open(work / log, "ab") as out:
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env,
                                cwd=work / "files", start_new_session=True).pid


def start(name, root):
    work = Path(root).resolve() / name
    work.mkdir(parents=True)
    (work / MARK).touch()
    fixtures(work / "files")
    app = work / "app"
    app.mkdir()
    for f in ("main.py", "scanner.png", "scanner.ico"):
        shutil.copy(REPO / f, app)
    (work / "home").mkdir()
    (work / "bin").mkdir()
    for tool in ("xdg-open", "x-www-browser", "firefox"):
        stub = work / "bin" / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> {work}/opened.log\n')
        stub.chmod(0o755)
    shutil.copy(Path(__file__).with_name("drive.py"), work)

    display = next(f":{n}" for n in range(100, 300) if not any(
        f"@/tmp/.X11-unix/X{n}\n" in line for line in open("/proc/net/unix")))
    xroot = os.environ.get("PDFE_XROOT")
    env = {"PATH": f"{work}/bin:/usr/bin:/bin", "HOME": str(work / "home"), "DISPLAY": display, "LANG": "C.UTF-8",
           "BROWSER": str(work / "bin/firefox")}
    xenv = dict(env)
    xvfb = ["Xvfb", display, "-screen", "0", "1400x900x24", "-nolisten", "tcp"]
    openbox = "openbox"
    if xroot:
        xenv.update(LD_LIBRARY_PATH=f"{xroot}/usr/lib/x86_64-linux-gnu", XDG_CONFIG_DIRS=f"{xroot}/etc/xdg",
                    XDG_DATA_DIRS=f"{xroot}/usr/share")
        openbox = f"{xroot}/usr/bin/openbox"
        xvfb = ["unshare", "-rm", "bash", "-c",
                'mount -t overlay overlay -o lowerdir="$0/usr/bin:/usr/bin" /usr/bin && exec "$@"', xroot, *xvfb]
    pids = [spawn(xvfb, work, xenv, "x.log")]
    time.sleep(3)
    pids.append(spawn([openbox], work, xenv, "x.log"))
    time.sleep(1)
    config = {"workdir": str(work), "files": str(work / "files"), "display": display, "env": env, "xenv": xenv,
              "xdotool": f"{xroot}/usr/bin/xdotool" if xroot else "xdotool", "python": f"{REPO}/.venv/bin/python", "pids": pids}
    (work / "driver.json").write_text(json.dumps(config))
    subprocess.run([sys.executable, work / "drive.py", "restart"], check=True, stdout=subprocess.DEVNULL)
    print(json.dumps({"base_url": f"desktop app on display {display}", "workdir": str(work), "files": str(work / "files"),
                      "drive": f"{REPO}/.venv/bin/python {work}/drive.py"}))


def stop(workdir):
    work = Path(workdir).resolve()
    if not (work / MARK).exists():
        sys.exit(f"{work} is not a sandbox")
    config = json.loads((work / "driver.json").read_text()) if (work / "driver.json").exists() else {"pids": []}
    app_pid = work / "app.pid"
    pids = config["pids"] + ([int(app_pid.read_text())] if app_pid.exists() else [])
    for pid in reversed(pids):
        try:  # only a process that still belongs to this sandbox
            if f"HOME={work}/home".encode() in Path(f"/proc/{pid}/environ").read_bytes():
                os.killpg(pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
    os.chmod(work / "files/readonly", 0o755)
    shutil.rmtree(work)
    print(json.dumps({"stopped": str(work)}))


p = argparse.ArgumentParser()
p.add_argument("action", choices=["start", "stop"])
p.add_argument("--name")
p.add_argument("--root")
p.add_argument("--workdir")
a = p.parse_args()
start(a.name, a.root) if a.action == "start" else stop(a.workdir)
