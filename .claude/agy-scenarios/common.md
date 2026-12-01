# The application: PDF Enhancer

A desktop app that turns phone photos and scans of paper into clean black-and-white PDFs. Left: the
file list (add, reorder, remove), page size and quality. Right: a live preview of the enhanced page
with arrow buttons and the file name above it. In the sidebar below the options: Save PDF (Cancel while
saving), progress, a status line and View on GitHub. Arrow and bin icons have tooltips on hover and focus.
Shortcuts: Ctrl+O add, Ctrl+S save, Esc cancel, Alt+Left/Right preview page, Alt+Up/Down reorder,
Delete remove (the last two with the list focused).

## Your sandbox

The app runs on its own 1400x900 virtual screen. Its working folder is `files/` ({{files}}):
`photos/` (phone photos of paper), `pdfs/`, `odd/` (unusual but legitimate), `hostile/` (malicious or
broken), `out/` (save your results here), `readonly/` (you may not write there).

## The one command you may run (anything else ends your run at once)

`{{drive}} COMMAND [arguments]`

Run it with no command first to see everything it can do: restart the app with files, screenshots,
mouse, keyboard, PDF inspection. One command per line: no `;` `&` `|` `>` `<` `$`, no backticks, no
`cd`, no other program. Put names with spaces in double quotes. Use `*` for names that contain
forbidden characters, e.g. `restart "odd/*quote*"`.

Work like this: do something, `shot step1`, then open the printed PNG with your image viewing tool to
see the window and find coordinates. Take a new screenshot after every action; coordinates move.
File dialogs are plain Tk dialogs: type a full path in "File name" and press Return. Opening files by
drag and drop cannot be simulated; `restart FILE ...` or Ctrl+O does the same.

Write your own notes and `findings.json` with your file tool, only in {{evidence_dir}}. Screenshots are
in `{{workdir}}/shots`; name them in your evidence.

## Oracles

- `pdfinfo out/x.pdf`: page count, page size in mm, height/width, compression.
  A4 is 210.0 x 297.0 mm (1.4143), Letter 215.9 x 279.4 (1.2941), Legal 215.9 x 355.6, A5 148 x 210.
- Every photo named A4 is a photo of an A4 sheet, letter_* of a Letter sheet, with black ruled lines at
  exactly 10%, 20%, ... 90% of the sheet's height. In a correct result they are evenly spaced.
- `sha FILE` before and after shows whether a source file changed. Sources must never change.
- `status` shows crashes, error output (a Python traceback is a finding) and memory.
- `opened` shows what the app asked the system to open. The app opens each saved PDF, on purpose.

## Known on purpose (not findings)

- Output is black and white. Plain bitmap fonts come from this virtual screen.
- Auto chooses A4, Letter or Legal only; A5 has A4's shape and must be chosen by hand.
- A page with no visible sheet edge is scaled to fit, not cropped.
- One unreadable file blocks saving until it is removed, so that no page goes missing silently.
- The app has a 4 GB memory ceiling here.
