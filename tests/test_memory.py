"""The record, settings, picking stills, voices and alphabets."""

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "hooks"), os.path.join(ROOT, "tests")]

import allow  # noqa: E402
from test_together import shot  # noqa: E402
from watcher import film, record, settings, speech  # noqa: E402


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        patch = mock.patch.dict(os.environ, XDG_CACHE_HOME=self.tmp, XDG_CONFIG_HOME=self.tmp + "/config",
                                XDG_RUNTIME_DIR=self.tmp)
        patch.start()
        self.addCleanup(patch.stop)


class Recording(Home):
    def picture(self, size=100):
        path = os.path.join(self.tmp, "p.png")
        with open(path, "wb") as file:
            file.write(b"x" * size)
        return path

    def test_everything_comes_back_in_order(self):
        book = record.Record("mine", "session")
        now = time.time()
        book.add("heard", at=now + 2, text="Stand together.", voice="B")
        book.add("stills", at=now, times=[now, now + 1], look=3, picture=self.picture())
        out = record.show()
        self.assertLess(out.index("2 stills"), out.index("heard voice B: \u201cStand together.\u201d"))
        path = [w for w in out.split() if w.endswith(".png")][0]
        self.assertTrue(allow.verdict({"tool_name": "Read", "tool_input": {"file_path": path}}))
        self.assertIsNone(allow.verdict({"tool_name": "Read", "tool_input": {
            "file_path": record.folder() + "/../../p.png"}}))
        if os.name == "posix":          # on Windows the profile folder keeps others out
            self.assertEqual(os.stat(record.folder()).st_mode & 0o777, 0o700)

    def test_corrected_voices(self):
        book = record.Record("mine", "session")
        book.add("heard", at=time.time(), text="One.", voice="", id="7-1")
        book.add("heard", at=time.time(), text="Two.", voice="B", id="7-2")
        book.add("voices", ids={"7-1": "A"})
        out = record.show()
        self.assertIn("voice A: \u201cOne.", out)
        self.assertIn("voice B: \u201cTwo.", out)
        self.assertNotIn("7-1", out)

    def test_a_stretch_of_time(self):
        book = record.Record("mine", "session")
        noon = record.moment("12:00:00", time.time())
        for minute in range(5):
            book.add("heard", at=noon + 60 * minute, text=f"line {minute}")
        out = record.show("12:01:00", "12:03")
        self.assertEqual([n for n in range(5) if f"line {n}" in out], [1, 2, 3])
        self.assertIn("Nothing is on record", record.show("13:00", None))

    def test_lives_as_long_as_asked(self):
        record.Record("one", "session").add("remark", text="first")
        record.Record("one", "session").add("remark", text="second")
        self.assertIn("first", record.show())
        record.Record("two", "session").add("remark", text="third")
        self.assertNotIn("first", record.show())
        record.end_session("one", "session")
        self.assertIn("third", record.show())
        record.end_session("two", "week")
        self.assertIn("third", record.show())
        record.end_session("two", "session")
        self.assertFalse(os.path.exists(record.folder()))
        record.Record("two", "off").add("remark", text="never")
        self.assertFalse(os.path.exists(record.folder()))

    def test_old_records_go(self):
        record.Record("one", "session").add("remark", text="old")
        past = time.time() - 2 * 86400
        os.utime(record.folder() + "/timeline.jsonl", (past, past))
        record.tidy("week")
        self.assertTrue(os.path.exists(record.folder()))
        record.tidy("session")
        self.assertFalse(os.path.exists(record.folder()))

    def test_pictures_have_a_limit(self):
        with mock.patch.object(record, "MOST", 250):
            book = record.Record("one", "session")
            for look in range(4):
                book.add("stills", at=time.time() + look, times=[time.time()], look=look, picture=self.picture())
        self.assertEqual(sum(n.endswith(".png") for n in os.listdir(record.folder())), 2)
        self.assertEqual(record.show().count("no longer kept"), 2)

    def test_long_records_come_in_pages(self):
        book = record.Record("one", "session")
        for i in range(600):
            book.add("heard", at=time.time() + i, text="word " * 20)
        self.assertIn("run it again with --from", record.show())


class HowLong(Home):
    def test_each_choice_lasts_as_long_as_it_says(self):
        for keep, days in (("day", 1), ("week", 7), ("month", 30)):
            for age, there in ((days - 0.5, True), (days + 0.5, False)):
                record.delete()
                record.Record("one", keep).add("remark", text="old")
                record.end_session("one", keep)
                past = time.time() - age * 86400
                os.utime(os.path.join(record.folder(), "timeline.jsonl"), (past, past))
                record.tidy(keep)
                self.assertEqual("old" in record.show(), there, (keep, age))

    def test_a_new_watch_drops_only_what_is_too_old(self):
        book = record.Record("one", "day")
        book.add("remark", at=time.time() - 2 * 86400, text="ancient")
        book.add("remark", at=time.time() - 3600, text="recent")
        record.Record("two", "day")
        self.assertIn("recent", record.show())
        self.assertNotIn("ancient", record.show())


class Settings(Home):
    def test_change_and_keep(self):
        settings.change([("detail", "high"), ("persona", "editor")])
        self.assertEqual((settings.load()["detail"], settings.load()["persona"]), ("high", "editor"))
        for bad in (("detail", "huge"), ("colour", "red"), ("speech", "../x")):
            with self.assertRaises(settings.BadSetting):
                settings.change([bad])
        self.assertEqual(settings.load()["detail"], "high")
        self.assertEqual(settings.reset()["detail"], "normal")

    def test_a_broken_file_is_not_fatal(self):
        os.makedirs(os.path.dirname(settings.path()))
        for text in ("{", "[]", '{"detail": 5}', json.dumps({"detail": ["x"]})):
            with open(settings.path(), "w") as file:
                file.write(text)
            self.assertEqual(settings.load()["detail"], "normal")


class Stills(unittest.TestCase):
    def test_fast_cuts_leave_no_gap(self):
        shots = [(i * 0.25, shot(i // 3)) for i in range(120)]          # 40 scenes in 30 seconds
        times = [s[0] for s in film.choose(shots, 9)]
        self.assertEqual(len(times), 9)
        steps = [b - a for a, b in zip([0] + times, times + [30])]
        self.assertLess(max(steps), 6)

    def test_every_scene_once_when_there_is_room(self):
        shots = [(i, shot(i // 4)) for i in range(20)]
        self.assertEqual({int(s[0]) // 4 for s in film.choose(shots, 6)}, {0, 1, 2, 3, 4})

    def test_nothing_to_choose_from(self):
        self.assertEqual(film.choose([], 6), [])


class Alphabets(unittest.TestCase):
    def play(self, lines, language="en"):
        with mock.patch.dict(os.environ, {"LC_ALL": language}):
            judge, out = speech.Alphabet(), []
        for line in lines:
            out += [x or "?" for x in judge.settle(line, line)]
        return out

    def test_one_odd_line_is_dropped(self):
        self.assertEqual(self.play(["What about TVs?", "Вот скилл агент", "The answer is no."]),
                         ["What about TVs?", "?", "The answer is no."])
        self.assertEqual(self.play(["Вот скилл агент", "The answer is no."]), ["?", "The answer is no."])

    def test_a_real_change_of_language_goes_through(self):
        self.assertEqual(self.play(["Hello.", "Привет.", "Как дела?", "Хорошо."]),
                         ["Hello.", "Привет.", "Как дела?", "Хорошо."])
        self.assertEqual(self.play(["Привет."], "ru"), ["Привет."])


class VoiceLetters(unittest.TestCase):
    def test_words_go_to_the_voice_that_was_speaking(self):
        marks = [(0.1, " Hey"), (0.4, ","), (0.5, " pal"), (0.8, "."), (1.6, " It's"), (1.8, " not"), (2.1, " poss"),
                 (2.3, "ible"), (2.5, ".")]
        self.assertEqual(speech.share(marks, [0.0, 1.5]), ["Hey, pal.", "It's not possible."])
        self.assertEqual(speech.share(marks, [0.0, 2.25]), ["Hey, pal. It's not possible.", ""])

    def voices(self, prints):
        voices = speech.Voices.__new__(speech.Voices)
        voices.start(0)
        patch = mock.patch.object(voices, "_print", side_effect=prints)
        patch.start()
        self.addCleanup(patch.stop)
        return voices

    def test_a_sentence_is_not_chopped_by_uncertain_pieces(self):
        talk = speech.Speech.__new__(speech.Speech)
        talk.voices = mock.Mock(letters={1: "", 2: "A", 3: "A?", 4: "", 5: "B"})
        talk.voices.add.side_effect = [1, 2, 3, 4, 5]
        pieces = [(i * speech.RATE, [0.1] * speech.RATE) for i in range(5)]
        self.assertEqual([(a / speech.RATE, b / speech.RATE, talk.voices.letters[n])
                          for a, b, n in talk._turns(0, None, pieces)], [(0, 4, "A"), (4, 5, "B")])

    def test_letters_settle_as_more_is_heard(self):
        a, b, near = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.3, 0.0, 0.95]
        voices = self.voices([a, b, a, near, a])
        second = [0.1] * speech.RATE
        self.assertIsNone(voices.add(0, second[:8000]))
        self.assertEqual([voices.add(t, s) for t, s in ((0, second), (5, second * 3), (10, second * 2))], [1, 2, 3])
        self.assertEqual(voices.letters[1], voices.letters[3])      # one second was too little by itself
        self.assertNotEqual(voices.letters[1], voices.letters[2])
        voices.add(20, second)
        self.assertEqual(voices.letters[4], voices.letters[3] + "?")
        used = set(voices.letters.values())
        voices.forget()
        voices.add(30, second * 3)
        self.assertNotIn(voices.letters[5], used)

    def test_pauses_do_not_make_new_people(self):
        one, drifted = [1.0, 0.0], [0.28, 0.96]
        voices = self.voices([one, drifted, drifted])
        voices.add(0, [0.1] * 32000)
        voices.add(2.7, [0.1] * 32000)          # right after: the same person goes on
        self.assertEqual(voices.letters[1], voices.letters[2])
        voices = self.voices([one, drifted])
        voices.add(0, [0.1] * 32000)
        voices.add(9, [0.1] * 32000)
        self.assertNotEqual(voices.letters[1], voices.letters[2])

    def test_long_talk_stays_quick(self):
        voices = self.voices([[1.0, 0.0] if i % 2 else [0.0, 1.0] for i in range(300)])
        for i in range(300):
            voices.add(i * 10, [0.1] * 32000)
        self.assertEqual(len(set(voices.letters.values())), 2)
        self.assertLessEqual(len(voices.said), speech.MANY + 1)

    def test_letters_go_past_z(self):
        self.assertEqual(speech.Voices._letter(26), "AA")


if __name__ == "__main__":
    unittest.main()
