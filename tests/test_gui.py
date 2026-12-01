import os
import sys
import tempfile
import time
import traceback
import unittest
from tkinter import TclError
from unittest import mock

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main as app  # noqa: E402


class Window(unittest.TestCase):
    """Each test drives a real, hidden window inside its main loop; skipped without a display."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.files = []
        for name in ("a.png", "b.png", "c.png"):
            self.files.append(os.path.join(self.dir, name))
            Image.new("RGB", (60, 80), "white").save(self.files[-1])
        try:
            self.win = app.ScannerApp(self.files)
        except TclError as e:
            if "display" not in str(e):
                raise  # a real failure to start must not pass as "no display"
            self.skipTest(str(e))
        self.win.withdraw()

    def wait(self, condition, seconds=20):
        end = time.time() + seconds
        while not condition():
            self.assertLess(time.time(), end, "timed out")
            self.pause(10)

    def pause(self, ms):
        done = app.tk.BooleanVar(self.win)
        self.win.after(ms, done.set, True)
        self.win.wait_variable(done)

    def drive(self, steps):
        failure = []

        def run():
            try:
                self.wait(lambda: self.win.total_pages() == 3 and self.win.preview_image)
                steps()
            except BaseException:
                failure.append(traceback.format_exc())
            finally:
                self.win.destroy()

        self.win.after(50, run)
        self.win.mainloop()
        if failure:
            self.fail(failure[0])

    def test_preview_follows_the_moved_file(self):
        def steps():
            row = self.win.tree.get_children()[1]
            self.win.tree.selection_set(row)
            self.wait(lambda: self.win.page_index == 1)
            self.win.move_selected(-1)
            self.assertEqual(self.win.page_index, 0)
            self.assertEqual(self.win.locate_page(), (self.files[1], 0))
        self.drive(steps)

    def test_preview_stays_on_its_page_when_another_file_is_removed(self):
        def steps():
            self.win.turn_page(1)
            self.win.turn_page(1)
            self.win.tree.selection_set(self.win.tree.get_children()[0])
            self.win.page_index = 2  # selecting previews the row; look at the last page again
            self.win.remove_selected()
            self.assertEqual(self.win.locate_page(), (self.files[2], 0))
        self.drive(steps)

    def test_list_is_usable_from_the_keyboard(self):
        def steps():
            self.win.turn_page(1)
            self.win.on_list_focus(None)  # Tab into the list: the shown file is the starting row
            rows = self.win.tree.get_children()
            self.assertEqual(self.win.tree.selection(), (rows[1],))
            self.assertEqual(self.win.tree.focus(), rows[1])
            self.win.extend_selection(1)
            self.assertEqual(self.win.tree.selection(), rows[1:])
            self.win.extend_selection(1)
            self.assertEqual(self.win.tree.selection(), rows[1:])
            self.win.extend_selection(-1)  # back towards the anchor: shrinks
            self.assertEqual(self.win.tree.selection(), (rows[1],))
        self.drive(steps)

    def test_focus_moves_on_when_a_page_button_disables_itself(self):
        def steps():
            self.win.turn_page(1)
            self.win.deiconify()
            self.win.focus_force()
            self.win.btn_next.focus_set()
            self.wait(self.win.btn_next.has_focus)
            self.win.turn_page(1)  # the last page
            self.wait(self.win.btn_prev.has_focus)
        self.drive(steps)

    def test_damaged_image_is_reported_before_saving(self):
        def steps():
            bad = os.path.join(self.dir, "bad.jpg")
            Image.effect_noise((400, 400), 80).convert("RGB").save(bad)
            with open(bad, "r+b") as f:
                f.truncate(5000)  # the header is fine, so only decoding finds the damage
            self.win.tree.selection_set(self.win.tree.get_children())
            self.win.remove_selected()
            self.win.add_files([bad])
            self.wait(lambda: self.win.preview_failed)
            entry = self.win.rows()[0]
            self.assertIn("damaged", entry.error)
            self.assertIn("damaged", self.win.lbl_status.cget("text"))
            with mock.patch.object(app.filedialog, "asksaveasfilename") as dialog:
                self.win.save_or_cancel()
                dialog.assert_not_called()
        self.drive(steps)

    def test_missing_file_is_called_missing_and_a_selected_broken_file_says_why(self):
        def steps():
            self.win.add_files([os.path.join(self.dir, "gone.pdf")])
            self.assertIn("gone.pdf can't be found", self.win.lbl_status.cget("text"))
            broken = os.path.join(self.dir, "empty.pdf")
            open(broken, "wb").close()
            self.win.add_files([broken])
            self.wait(lambda: self.win.rows()[-1].error)
            self.pause(200)
            self.win.set_status("something else")
            self.win.tree.selection_set(self.win.tree.get_children()[-1])
            self.wait(lambda: "empty.pdf" in self.win.lbl_status.cget("text"))
        self.drive(steps)

    def test_only_one_file_dialog_opens_at_a_time(self):
        def steps():
            for name, opener, answer in (("askopenfilenames", self.win.browse_file, ()),
                                         ("asksaveasfilename", self.win.save_or_cancel, "")):
                def second_click(**kwargs):
                    self.win.browse_file()
                    self.win.save_or_cancel()
                    return answer
                with mock.patch.object(app.filedialog, "askopenfilenames", side_effect=second_click) as add, \
                        mock.patch.object(app.filedialog, "asksaveasfilename", side_effect=second_click) as save:
                    opener()
                    self.assertEqual(add.call_count + save.call_count, 1, name)
                    opener()  # and it can be opened again afterwards
                    self.assertEqual(add.call_count + save.call_count, 2, name)
        self.drive(steps)

    def test_double_click_on_cancel_does_not_reopen_the_save_dialog(self):
        def steps():
            with mock.patch.object(app.filedialog, "asksaveasfilename", return_value=os.path.join(self.dir, "o.pdf")) as dialog:
                self.win.save_or_cancel()
                self.win.btn_save.invoke()
                worker = self.win.worker
                self.wait(lambda: not worker.is_alive())  # not join(): the worker posts to this thread
                for _ in range(10):  # the second click of a double-click lands just after the worker stops
                    self.pause(20)
                    self.win.btn_save.invoke()
                self.assertEqual(dialog.call_count, 1)
                self.wait(lambda: not self.win.is_busy())
                self.assertEqual(str(self.win.btn_save.cget("state")), "normal")
        self.drive(steps)


if __name__ == "__main__":
    unittest.main()
