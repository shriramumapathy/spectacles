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
        self.assertEqual(os.stat(record.folder()).st_mode & 0o777, 0o700)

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


class Settings(Home):
    def test_change_and_keep(self):
        settings.change([("detail", "high"), ("language", "ta")])
        self.assertEqual((settings.load()["detail"], settings.load()["language"]), ("high", "ta"))
        for bad in (("detail", "huge"), ("colour", "red"), ("language", "../x")):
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
        judge, out = speech.Alphabet(language), []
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

    def test_a_sentence_is_not_chopped_by_uncertain_pieces(self):
        talk = speech.Speech.__new__(speech.Speech)
        talk.voices = mock.Mock()
        second = [0.1] * speech.RATE
        talk.voices.split.return_value = [(i * speech.RATE, second) for i in range(5)]
        talk.voices.who.side_effect = ["", "A", "A?", "", "B"]
        self.assertEqual([(a / speech.RATE, b / speech.RATE, who) for a, b, who in talk._turns(None)],
                         [(0, 4, "A"), (4, 5, "B")])

    def test_letters(self):
        voices = speech.Voices.__new__(speech.Voices)
        voices.known, voices.next = [], 0
        a, b = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
        long = [0.1] * 32000
        with mock.patch.object(voices, "_print", side_effect=[a, b, a, [0.43, 0.1, 0.9], b, a]):
            self.assertEqual([voices.who(long) for _ in range(4)], ["A", "B", "A", "A?"])
            voices.forget()
            self.assertEqual([voices.who(long) for _ in range(2)], ["C", "D"])
        self.assertEqual(voices.who([0.1] * 8000), "")
        self.assertEqual(speech.Voices._letter(26), "AA")


if __name__ == "__main__":
    unittest.main()
