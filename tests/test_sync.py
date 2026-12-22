"""Words under the right picture, bursts, personas and where remarks go. No desktop needed."""

import json
import os
import random
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from watcher import daemon, film, personas, record, settings, speech, sync  # noqa: E402

COLS, ROWS = film.SMALL


def picture(seed, spot=None):
    """A tiny scene, with a bright thing at a spot."""
    rnd = random.Random(seed)
    out = bytearray(rnd.randrange(40, 120) for _ in range(COLS * ROWS * 3))
    if spot is not None:
        out[spot * 3:spot * 3 + 6] = b"\xff" * 6
    return bytes(out)


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp.name, "XDG_CACHE_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def watcher(self, mode="video", **more):
        watcher = daemon.Watcher(mode, None, **more)
        watcher.frame = mock.Mock()
        watcher.said = []
        watcher._say = lambda text: watcher.said.append(text) or True
        return watcher


class Matching(unittest.TestCase):
    shots = [(i / 4, picture(i // 8)) for i in range(32)]       # four scenes of two seconds

    def test_every_word_gets_the_still_of_its_scene(self):
        spans = film.spans(self.shots, [self.shots[i] for i in (3, 11, 19, 27)])
        self.assertEqual([s[2] for s in spans], [1, 2, 3, 4])
        text = sync.place("put aside your petty squabbles", [1.2, 1.7, 1.8, 3.0, 4.2], [(7, spans)], 7)
        self.assertEqual(text, "[still 1] put aside [still 2] your petty [still 3] squabbles")

    def test_an_older_look_and_an_unseen_shot_are_named(self):
        spans = film.spans(self.shots, [self.shots[3], self.shots[27]])
        self.assertEqual([s[2] for s in spans], [1, 0, 2])
        self.assertEqual(sync.place("one two three", [1, 4, 99], [(7, spans)], 8),
                         "[look 7, still 1] one [look 7, a shot not in the stills] two three")

    def test_a_cut_back_counts_as_the_same_still(self):
        shots = [(i, picture(i // 2 % 2)) for i in range(8)]
        self.assertEqual([s[2] for s in film.spans(shots, [shots[0], shots[2]])], [1, 2, 1, 2])

    def test_words_without_times_are_spread_out(self):
        self.assertEqual(sync.times(10, "a b c d", None, 14), [10, 11, 12, 13])
        self.assertEqual(sync.times(10, "a b", [0.5, 3]), [10.5, 13])
        self.assertEqual(sync.times(10, "a b", [0.5]), [10, 10])


class Bursts(unittest.TestCase):
    def test_a_small_thing_flying_through_a_calm_scene(self):
        shots = [(i / 8, picture(1, 30 + 24 * min(9, i - 40) if i >= 40 else 30)) for i in range(80)]
        times = [s[0] for s in film.burst(shots)]
        self.assertEqual(len(times), film.BURST)
        self.assertTrue(4.9 <= times[0] and times[-1] <= 6.6, times)

    def test_calm_scenes_and_cuts_give_none(self):
        self.assertEqual(film.burst([(i / 8, picture(1)) for i in range(80)]), [])
        self.assertEqual(film.burst([(i / 8, picture(i // 10)) for i in range(80)]), [])
        self.assertEqual(film.burst([]), [])


class Waiting(Home):
    def test_a_strip_ends_where_the_words_end(self):
        watcher = self.watcher(sound=True)
        self.assertGreater(watcher._known(), 1e12)             # not hearing yet, so nothing to wait for
        watcher.hears = watcher.ears_loaded = True
        now = time.time()
        watcher._note({"kind": "upto", "at": now - 3})
        self.assertAlmostEqual(watcher._known(), now - 3, 1)
        watcher.worked_out = now - 60
        self.assertAlmostEqual(watcher._known(), now - daemon.HOLD, 1)
        watcher.briefs = ["what was that?"]
        self.assertGreater(watcher._known(), 1e12)             # the user is waiting

    def test_later_words_wait_for_the_next_strip(self):
        watcher = self.watcher()
        now = time.time()
        watcher.heard = [(now - 5, "first", False, "", None, [now - 5]), (now, "second", False, "", None, [now])]
        self.assertIn("first", watcher._heard_lines(0, until=now - 2)[0])
        self.assertIn("second", watcher._heard_lines(0)[0])

    def test_the_record_matches_them_too(self):
        now = time.time()
        book = record.Record("s", "session")
        book.add("stills", at=now, times=[now], look=1, spans=[[now, now + 2, 1], [now + 2, now + 4, 2]])
        book.add("heard", at=now + 1, text="hello there", times=[0, 2])
        self.assertIn("\u201c[look 1, still 1] hello [look 1, still 2] there\u201d", record.show())


class Film(Home):
    def watch(self, talking, every):
        watcher = self.watcher("narrate")
        watcher.detector, watcher.reel = types.SimpleNamespace(share=0), mock.Mock()
        watcher.talked = time.time() if talking else 0
        for tick in range(100):
            watcher.detector.share = 0.9 if tick % every == 0 else 0
            watcher._notice_motion(tick * daemon.TICK)
        return watcher.rolling

    def test_slides_with_a_speaker_are_film(self):
        self.assertTrue(self.watch(True, 15))
        self.assertFalse(self.watch(False, 15))         # switching windows in silence
        self.assertFalse(self.watch(True, 40))

    def test_new_words_over_old_pictures_keep_the_pictures(self):
        for before, looks in ((True, 0), (False, 1)):
            watcher = self.watcher()
            watcher.reel = mock.Mock(last=b"x", cuts=0)
            watcher.reel.shots = [(100 + i, picture(1), b"") for i in range(9)]
            watcher.reel.until.return_value = watcher.reel.shots
            watcher.reel.cut.return_value = ([100], b"", 1, 1)
            watcher.memory = mock.Mock()
            watcher.memory.looped.return_value = True
            watcher.heard = [(101, "hey pal", before, "", None, [101])]
            watcher._save, watcher._hand, watcher._keep = mock.Mock(return_value="p"), mock.Mock(), mock.Mock()
            watcher.last_sent = 0
            watcher._film(1000, b"")
            self.assertEqual(watcher.looks, looks)


class Talking(Home):
    def handed(self, watcher, lines=()):
        near = mock.Mock()
        watcher.helper = near
        watcher._hand(0, list(lines))
        return json.loads(near.sendall.call_args[0][0])["lines"]

    def test_the_helper_learns_its_persona_once_and_when_it_changes(self):
        watcher = self.watcher(persona="heckler")
        self.assertTrue(self.handed(watcher)[0].startswith("persona: heckler. "))
        self.assertFalse(any("persona" in line for line in self.handed(watcher)))
        settings.change([("custom", "Talk like a pirate.")])
        watcher._new_settings()
        self.assertEqual(self.handed(watcher)[0], "persona: written by the user. Talk like a pirate.")

    def test_pace_follows_the_persona(self):
        for name, told in (("commentator", False), ("friend", True), ("lookout", True)):
            watcher = self.watcher(persona=name)
            watcher.greeted = True
            watcher.remarks.append((time.time() - 12, "x"))
            self.assertEqual(any("At your pace" in line for line in self.handed(watcher)), told, name)

    def test_remarks_on_a_video_stay_beside_the_box(self):
        watcher = self.watcher()
        watcher._remark("nice cut")
        self.assertEqual(watcher.said, [])
        watcher.frame.say.assert_called_with("nice cut")
        watcher._remark("your test failed", important=True)
        self.assertEqual(len(watcher.said), 1)
        self.assertFalse(watcher.unsaid)
        settings.change([("chat", "on")])
        watcher._new_settings()
        watcher._remark("another")
        self.assertEqual(len(watcher.said), 2)
        settings.change([("chat", "off")])
        watcher._new_settings()
        watcher._remark("third", important=True)
        self.assertEqual(len(watcher.said), 2)
        work = self.watcher("quiet")
        work.settings = dict(work.settings, chat="auto")
        work._remark("it broke")
        self.assertEqual(len(work.said), 1)

    def test_personas_differ_in_tone_and_pace(self):
        self.assertEqual(len(personas.ALL), 5)
        self.assertEqual(len({one["pace"] for one in personas.ALL.values()}), 5)
        self.assertEqual(settings.ALL["persona"][1], personas.NAMES)


class SecondTry(unittest.TestCase):
    def words(self, *answers):
        words, answers, self.lengths = speech.Words.__new__(speech.Words), list(answers), []

        def run(_name, samples):
            self.lengths.append(len(samples))
            text, words.marks = answers.pop(0)
            return text, "en"
        words._run = run
        return words

    def test_a_clip_that_came_back_empty_is_tried_again_with_silence_around_it(self):
        words = self.words(("", []), ("Hey pal, good to see you", [(0.5, " Hey")]))
        self.assertEqual(words.run("european", [0.1] * 48000)[0], "Hey pal, good to see you")
        self.assertEqual(self.lengths, [48000, 48000 + 2 * int(speech.AROUND * speech.RATE)])
        self.assertAlmostEqual(words.marks[0][0], 0.2)

    def test_no_second_try_without_need(self):
        self.words(("It is not possible", [])).run("european", [0.1] * 48000)
        self.words(("", [])).run("european", [0.1] * 8000)
        words = self.words(("Doom", [(0.1, " Doom")]), ("", []))
        self.assertEqual((words.run("european", [0.1] * 48000)[0], words.marks), ("Doom", [(0.1, " Doom")]))


class Choices(Home):
    def test_custom(self):
        with self.assertRaises(settings.BadSetting):
            settings.change([("persona", "custom")])
        self.assertEqual(settings.change([("custom", "Be brief.")])["persona"], "custom")
        self.assertEqual(settings.change([("persona", "editor")])["custom"], "Be brief.")
        for bad in ("x" * 1201, "a\nb"):
            with self.assertRaises(settings.BadSetting):
                settings.change([("custom", bad)])

    def test_voices_go_off_for_those_who_never_chose_them(self):
        os.makedirs(os.path.dirname(settings.path()))
        with open(settings.path(), "w") as file:
            json.dump({"voices": "on", "detail": "high"}, file)     # as earlier versions wrote it
        self.assertEqual((settings.load()["voices"], settings.load()["detail"]), ("off", "high"))
        settings.change([("voices", "on")])
        self.assertEqual(settings.load()["voices"], "on")


if __name__ == "__main__":
    unittest.main()
