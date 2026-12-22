"""Token counts, the user's own speech model and the loop filter. No desktop needed."""

import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from watcher import hearing, record, settings, speech, usage  # noqa: E402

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
        if os.name == "posix":          # on Windows the profile folder keeps others out
            self.assertEqual(os.stat(kept).st_mode & 0o777, 0o600)
        record.end_session("s1", "session")
        self.assertFalse(os.path.exists(kept))
        self.assertIn("no token breakdown", usage.show())

    def test_history_lists_what_is_on_record(self):
        self.assertIn("No watches are on record", usage.history())
        counted = usage.measure(self.path)[0]["start"]
        book = record.Record("s1", "week", self.path)
        book.add("start", at=counted + 9, text="video mode, with sound")
        book.add("title", at=counted + 9, text="A trailer | YouTube")
        book.add("stills", at=counted + 10, times=[counted + 10], look=1)
        book.add("heard", at=counted + 11, text="hello")
        self.assertIn("so far", usage.history())
        book.add("stop", at=counted + 74, text="stopped")
        out = usage.history(keep="week")
        self.assertIn("| A trailer / YouTube | 1m 05s | 1 | 1 | 10,035 | $", out)
        self.assertIn("kept for a week", out)
        self.assertIn("| Watching, nothing to say | Sonnet 5.5 |", usage.history(1))
        self.assertIn("There is no watch 2", usage.history(2))

    def test_counts_outlive_their_session(self):
        counted = usage.measure(self.path)[0]["start"]
        with mock.patch.object(record.time, "time", return_value=counted + 100):
            book = record.Record("s1", "week", self.path)
            book.add("start", at=counted + 9, text="quiet mode")
            book.add("stop", at=counted + 30, text="stopped")
            record.Record("s2", "week", "/another.jsonl").add("start", at=counted + 60, text="quiet mode")
        os.unlink(self.path)                # Claude Code tidied up
        out = usage.history(keep="week")
        self.assertIn("| 10,035 |", out)
        self.assertIn("| 1 |", out.split("not known")[0].splitlines()[-1])      # the newer one, not counted

    def test_a_watch_without_counts_is_still_listed(self):
        record.Record("s1", "week").add("start", text="quiet mode, without sound")
        self.assertIn("| A box (quiet mode, without sound) | 0m 00s so far | 0 | 0 | not known | not known |", usage.history())

    def test_not_shown_unasked(self):
        self.assertEqual(settings.ALL["usage"][0], "off")

    def test_unknown_model_has_no_price(self):
        self.assertIsNone(usage._price(full("sonnet 4.5")))
        self.assertIsNone(usage._price("something-else"))
        self.assertEqual(usage._name(full("haiku 5.5")), "Haiku 5.5")


class OwnModel(unittest.TestCase):
    """The user's own speech model, told apart by its files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        patch = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp.name, "XDG_DATA_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def folder(self, *names):
        path = tempfile.mkdtemp(dir=self.dir)
        for name in names:
            open(os.path.join(path, name), "w").close()
        return path

    def test_kinds(self):
        for kind, names in (("transducer", ("encoder.onnx", "encoder.int8.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt")),
                            ("whisper", ("tiny-encoder.onnx", "tiny-decoder.onnx", "tiny-tokens.txt")),
                            ("ctc", ("model.int8.onnx", "tokens.txt"))):
            self.assertEqual(hearing.kind(hearing.files(self.folder(*names))), kind)
        first = hearing.files(self.folder("encoder.onnx", "encoder.int8.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt"))
        self.assertTrue(first["encoder"].endswith("encoder.int8.onnx"))
        for names in ((), ("model.onnx",), ("tokens.txt",), ("encoder.onnx", "tokens.txt")):
            self.assertEqual(hearing.files(self.folder(*names)), {})

    def test_setting(self):
        good = self.folder("model.onnx", "tokens.txt")
        built_in = hearing.megabytes()
        settings.change([("speech", good)])
        self.assertEqual(hearing.own(), good)
        self.assertEqual(built_in - hearing.megabytes(), hearing.MB[hearing.BUILT_IN])
        for bad in ("hindi", "relative/path", self.folder()):
            with self.assertRaises(settings.BadSetting):
                settings.change([("speech", bad)])
        os.unlink(os.path.join(good, "model.onnx"))
        self.assertIsNone(hearing.own())            # gone, so back to the built-in one

    def test_what_earlier_versions_saved_does_not_get_in_the_way(self):
        os.makedirs(os.path.dirname(settings.path()))
        with open(settings.path(), "w") as file:
            json.dump({"speech": "tamil", "language": "ta", "detail": "high", "version": 2}, file)
        now = settings.load()
        self.assertEqual((now["speech"], now["detail"]), ("default", "high"))
        self.assertNotIn("language", now)


class Glance(unittest.TestCase):
    """A second look at loud sound that the detector took for music."""

    def glance(self, kind, text):
        words = speech.Words.__new__(speech.Words)
        words.kind = kind
        words.run = lambda samples: text
        return words.glance([0.0])

    def test_only_real_lines_from_models_that_stay_silent(self):
        line = "we are going to need a miracle"
        for kind in ("transducer", "ctc"):
            self.assertEqual(self.glance(kind, line), line)
            self.assertEqual(self.glance(kind, "oh"), "")
        self.assertEqual(self.glance("whisper", line), "")


class Loops(unittest.TestCase):
    def test_loops_go_and_speech_stays(self):
        self.assertEqual(speech.unlooped("ஏய் " * 11), "")
        self.assertEqual(speech.unlooped("I am not going to say it " + "no, " * 4), "I am not going to say it no,")
        for fine in ("no no no, not again", "very very good", "", "He said that that was that."):
            self.assertEqual(speech.unlooped(fine), fine)


if __name__ == "__main__":
    unittest.main()
