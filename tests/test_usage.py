"""Token counts, language choice and the loop filter. No desktop needed."""

import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from watcher import hearing, record, speech, usage  # noqa: E402

WATCH = 'python3 "/x/spectacles/scripts/watch.py"'


def full(name):
    """The name a model has in the files, from the one people use."""
    return "claude-" + name.replace(" ", "-").replace(".", "-")


def call(number, model, tools=(), fresh=10, saved=100, cached=1000, out=5):
    content = [{"type": "tool_use", "id": i, "name": n, "input": g} for i, n, g in tools] or [{"type": "text", "text": "x"}]
    return {"type": "assistant", "timestamp": f"2026-12-22T10:00:{number:02d}.000Z",
            "message": {"id": f"m{number}{model}", "model": model, "content": content,
                        "usage": {"input_tokens": fresh, "cache_creation_input_tokens": saved,
                                  "cache_read_input_tokens": cached, "output_tokens": out}}}


def said(text):
    return {"type": "user", "message": {"content": text}}


def told(tool, text):
    return said(f"<task-notification><tool-use-id>{tool}</tool-use-id>{text}</task-notification>")


def event(task, text):
    """How a line from a running monitor arrives: with the id of the task, not of the call that started it."""
    return said(f"<task-notification><task-id>{task}</task-id><event>{text}</event></task-notification>")


class Usage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.path = os.path.join(self.tmp.name, "abc.jsonl")
        big, small = full("opus 5.5"), full("sonnet 5.5")
        start = call(2, big, [("b1", "Bash", {"command": WATCH + " start --mode video"})])
        self.write(self.path, [
            said("fix my code"), call(1, big, [("z", "Bash", {"command": "make"})]),
            said("<command-name>/spectacles:on</command-name>"), start, start,     # one answer over two lines
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "READY"}]}},
            call(3, big, [("mon", "Monitor", {"command": WATCH + " events"}),
                          ("ag", "Agent", {"subagent_type": "spectacles:watcher"})]),
            {"type": "user", "toolUseResult": {"taskId": "bg1"},
             "message": {"content": [{"type": "tool_result", "tool_use_id": "mon", "content": "started"}]}},
            event("bg1", "[spectacles] remark (10:00): hi"), call(4, big),
            said("what is he saying?"), call(5, big),
            said("now fix that file"), call(6, big, [("e", "Edit", {})]),
            event("bg2", "[spectacles] remark"), call(7, big),
            told("mon", "[spectacles] ended: stopped"), call(8, big),
            said("thanks"), call(9, big),
            said("who said that?"), call(10, big, [("r", "Bash", {"command": WATCH + " record"})])])
        folder = os.path.join(self.tmp.name, "abc", "subagents")
        os.makedirs(folder)
        tool = "mcp__plugin_spectacles_watcher__next"
        self.write(os.path.join(folder, "agent-1.jsonl"), [
            call(3, small, [("n", tool, {})]), call(4, small, [("n", tool, {"remark": "hi"})]), call(8, small)])
        with open(os.path.join(folder, "agent-1.meta.json"), "w") as file:
            json.dump({"agentType": "spectacles:watcher", "toolUseId": "ag"}, file)

    @staticmethod
    def write(path, entries):
        with open(path, "w") as file:
            file.writelines(json.dumps(e) + "\n" for e in entries)

    def test_each_call_goes_to_its_task_once(self):
        watch, = usage.measure(self.path)
        calls = {key.split("|")[0]: row["calls"] for key, row in watch["rows"].items()}
        self.assertEqual(calls, {usage.START: 2, usage.POSTING: 1, usage.ANSWERS: 2, usage.WRAP: 1,
                                 usage.WATCHING: 1, usage.REMARKS: 1, usage.NOTES: 1})
        row = watch["rows"][f"{usage.WATCHING}|{full('sonnet 5.5')}"]
        self.assertAlmostEqual(row["cost"], (10 * 2 + 100 * 2 * 1.25 + 1000 * 0.1 + 5 * 10) / 1e6)

    def test_stored_with_the_record_and_gone_with_it(self):
        self.assertIn("no token breakdown", usage.show())
        book = record.Record("s1", "session", self.path)
        book.add("start", text="x")
        out = usage.show()
        self.assertIn("| Watching, nothing to say | Sonnet 5.5 | 1 | 1,115 | 11% |", out)
        self.assertIn("Total: 10,035 tokens, about $", out)
        kept = os.path.join(record.folder(), record.USAGE)
        self.assertEqual(os.stat(kept).st_mode & 0o777, 0o600)
        record.end_session("s1", "session")
        self.assertFalse(os.path.exists(kept))
        self.assertIn("no token breakdown", usage.show())

    def test_unknown_model_has_no_price(self):
        self.assertIsNone(usage._price(full("sonnet 4.5")))
        self.assertIsNone(usage._price("something-else"))
        self.assertEqual(usage._name(full("haiku 5.5")), "Haiku 5.5")


class Languages(unittest.TestCase):
    def words(self, have, spoken="auto", language="auto", hears="en"):
        used = []

        class Fake(speech.Words):
            def _load(self, name):
                return name

            def run(self, name, samples):
                used.append(name)
                self.used = name
                return "text", hears
        words = Fake(types.SimpleNamespace(), have, spoken, language)
        words.heard = used
        return words

    def test_a_language_gets_its_own_model(self):
        have = list(hearing.LANGUAGES)
        for language, model in (("ta", "tamil"), ("hi", "hindi"), ("en", "european"), ("ja", "world")):
            self.assertEqual(self.words(have, language=language).pick, model)
        self.assertEqual(self.words(["world"], language="ta").pick, "world")
        self.assertEqual(self.words(["european", "tamil"]).pick, "european")
        self.assertEqual(self.words(["european", "tamil"], "tamil").pick, "tamil")

    def test_it_is_noticed_by_listening(self):
        for hears, model in (("ta", "tamil"), ("hi", "hindi"), ("ur", "hindi"), ("en", "european"), ("ja", "world")):
            words = self.words(list(hearing.LANGUAGES), hears=hears)
            for _ in range(3):
                words.text([0.0] * 5 * speech.RATE)
            self.assertEqual(words.pick, model, hears)

    def test_a_change_keeps_what_is_loaded(self):
        words = self.words(["european", "hindi", "tamil"], language="ta")
        words.choose("auto", "hi")
        self.assertEqual((words.pick, set(words.models)), ("hindi", {"hindi"}))


class Glance(unittest.TestCase):
    """A second look at loud sound that the detector took for music."""

    def glance(self, model, text):
        words = speech.Words.__new__(speech.Words)
        words.pick = model
        words.run = lambda name, samples: (text, "")
        return words.glance([0.0])

    def test_only_real_lines_from_models_that_stay_silent(self):
        line = "we are going to need a miracle"
        for model in ("european", "hindi", "tamil"):
            self.assertEqual(self.glance(model, line), line)
            self.assertEqual(self.glance(model, "oh"), "")
        self.assertEqual(self.glance("world", line), "")


class Loops(unittest.TestCase):
    def test_loops_go_and_speech_stays(self):
        self.assertEqual(speech.unlooped("ஏய் " * 11), "")
        self.assertEqual(speech.unlooped("I am not going to say it " + "no, " * 4), "I am not going to say it no,")
        for fine in ("no no no, not again", "very very good", "", "He said that that was that."):
            self.assertEqual(speech.unlooped(fine), fine)


if __name__ == "__main__":
    unittest.main()
