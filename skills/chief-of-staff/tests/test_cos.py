"""cos.py: the split and its checks, approval before anything starts, the agent cap, outward steps held
for a yes, notes a later session can pick up, and the proof that parts ran at the same time.
Offline. Run: python3 -m unittest discover chief-of-staff/tests"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "cos.py"
sys.path.insert(0, str(SCRIPT.parent))
import cos as C  # noqa: E402


def split(n=3, **extra):
    parts = [{"id": "p%d" % i, "title": "Part %d" % i, "task": "Research topic %d" % i,
              "returns": "a short list with links"} for i in range(1, n + 1)]
    s = {"goal": "Launch the newsletter", "parts": parts}
    s.update(extra)
    return s


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, CHIEF_OF_STAFF_HOME=os.path.join(self.tmp.name, "cos"))
        self.env.pop("CHIEF_OF_STAFF_MAX_AGENTS", None)

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args, rc=0, env=None):
        r = subprocess.run([sys.executable, str(SCRIPT)] + list(args), env=env or self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def plan(self, s, *extra):
        path = os.path.join(self.tmp.name, "split.json")
        with open(path, "w") as f:
            json.dump(s, f)
        return self.cli("plan", "newsletter", "--file", path, *extra)

    def state(self):
        with open(os.path.join(self.tmp.name, "cos", "newsletter", "plan.json")) as f:
            return json.load(f)


class Split(unittest.TestCase):
    def test_good_split(self):
        self.assertEqual(C.validate_split(split()), [])

    def test_one_part_is_not_a_team(self):
        self.assertTrue(any("at least 2" in p for p in C.validate_split(split(1))))

    def test_no_chains(self):
        s = split()
        s["parts"][1]["depends_on"] = "p1"
        self.assertTrue(any("same time" in p for p in C.validate_split(s)))

    def test_outward_words_must_be_marked(self):
        s = split()
        s["parts"][0]["task"] = "Email the ten sponsors the pitch"
        self.assertTrue(any("outward" in p for p in C.validate_split(s)))
        s["parts"][0]["outward"] = True
        self.assertTrue(any("outward_step" in p for p in C.validate_split(s)))
        s["parts"][0]["outward_step"] = "sending the ten emails"
        self.assertEqual(C.validate_split(s), [])
        s["parts"][0] = dict(s["parts"][0], outward=False, outward_step="")
        self.assertEqual(C.validate_split(s), [])  # explicitly marked as drafting only


class Flow(Base):
    def test_nothing_starts_before_the_go(self):
        out = self.plan(split()).stdout
        self.assertIn("Nothing has started", out)
        self.assertIn("Returns: a short list with links", out)
        self.assertIn("approved", self.cli("launch", "newsletter", rc=2).stderr)
        self.assertIn("approved", self.cli("start", "newsletter", "p1", rc=2).stderr)

    def test_default_cap_is_5_and_extra_parts_wait(self):
        self.plan(split(7))
        self.assertEqual(self.state()["max_agents"], 5)
        self.cli("approve", "newsletter")
        out = self.cli("launch", "newsletter").stdout
        self.assertEqual(out.count("=== AGENT"), 5)
        self.assertIn("2 more wait for a slot", out)
        for i in range(1, 6):
            self.cli("start", "newsletter", "p%d" % i)
        self.assertIn("slots are busy", self.cli("start", "newsletter", "p6", rc=2).stderr)
        self.assertIn("slots are busy", self.cli("launch", "newsletter").stdout)
        out = self.cli("finish", "newsletter", "p1", "--result", "Found 4 sponsors").stdout
        self.assertIn("slot is free", out)
        self.assertEqual(self.cli("launch", "newsletter").stdout.count("=== AGENT"), 1)
        self.cli("start", "newsletter", "p6")

    def test_cap_is_configurable(self):
        self.plan(split(4), "--max", "2")
        self.assertEqual(self.state()["max_agents"], 2)
        env = dict(self.env, CHIEF_OF_STAFF_MAX_AGENTS="3")
        path = os.path.join(self.tmp.name, "split.json")
        self.cli("plan", "other", "--file", path, env=env)
        with open(os.path.join(self.tmp.name, "cos", "other", "plan.json")) as f:
            self.assertEqual(json.load(f)["max_agents"], 3)

    def test_brief_forbids_outward_actions_and_names_the_held_step(self):
        s = split(2)
        s["parts"][0].update(task="Draft and send the launch email", outward=True, outward_step="sending the email")
        self.plan(s)
        self.cli("approve", "newsletter")
        out = self.cli("launch", "newsletter").stdout
        self.assertIn("Never do anything that reaches the outside world", out)
        self.assertIn("held for the person's yes: sending the email", out)
        self.assertIn("finish newsletter p1", out)

    def test_outward_step_needs_a_yes_after_the_work(self):
        s = split(2)
        s["parts"][0].update(task="Draft and send the launch email", outward=True, outward_step="sending the email")
        self.plan(s)
        self.cli("approve", "newsletter")
        self.cli("release", "newsletter", "p1", "--yes-from", "go", rc=2)  # not prepared yet
        self.cli("start", "newsletter", "p1")
        self.cli("start", "newsletter", "p2")
        self.cli("finish", "newsletter", "p1", "--result", "Draft: Hello readers")
        self.cli("finish", "newsletter", "p2", "--result", "List of 3 topics")
        notes = Path(self.tmp.name, "cos", "newsletter", "notes.md").read_text(encoding="utf-8")
        self.assertIn("Ask for a yes before the outward step in p1", notes)
        self.assertIn("Held for a yes: p1", self.cli("check", "newsletter").stdout)
        self.cli("release", "newsletter", "p1", "--yes-from", "Sam: yes, send it")
        self.assertEqual(self.state()["parts"][0]["released"]["yes"], "Sam: yes, send it")
        self.cli("release", "newsletter", "p2", "--yes-from", "x", rc=2)

    def test_notes_hold_split_results_done_and_next(self):
        self.plan(split(2))
        self.cli("approve", "newsletter")
        self.cli("start", "newsletter", "p1")
        self.cli("start", "newsletter", "p2")
        res = os.path.join(self.tmp.name, "r.md")
        with open(res, "w") as f:
            f.write("# Result\nThree sponsors fit: A, B, C.\nDetails...\n")
        self.cli("finish", "newsletter", "p1", "--result-file", res)
        self.cli("next", "newsletter", "--add", "Pick one sponsor")
        notes = Path(self.tmp.name, "cos", "newsletter", "notes.md").read_text(encoding="utf-8")
        for words in ("## Split", "## Results", "## Done", "## Next", "Three sponsors fit", "Waiting on p2",
                      "Pick one sponsor"):
            self.assertIn(words, notes)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "cos", "newsletter", "results", "p1.md")))
        # a later session picks it up from disk
        self.assertIn("1 done, 1 running", self.cli("status", "newsletter").stdout)
        self.assertIn("1 of 2 parts done", self.cli("list").stdout)

    def test_check_passes_when_parts_overlap(self):
        self.plan(split(3))
        self.cli("approve", "newsletter")
        for i in (1, 2, 3):
            self.cli("start", "newsletter", "p%d" % i)
        for i in (1, 2, 3):
            self.cli("finish", "newsletter", "p%d" % i, "--result", "ok %d" % i)
        out = self.cli("check", "newsletter").stdout
        self.assertIn("PASS", out)
        self.assertIn("up to 3 agents at once", out)

    def test_check_fails_when_parts_ran_one_after_another(self):
        self.plan(split(3))
        self.cli("approve", "newsletter")
        for i in (1, 2, 3):
            self.cli("start", "newsletter", "p%d" % i)
            self.cli("finish", "newsletter", "p%d" % i, "--result", "ok")
        self.assertIn("one after another", self.cli("check", "newsletter", rc=1).stdout)

    def test_check_fails_when_unfinished(self):
        self.plan(split(2))
        self.cli("approve", "newsletter")
        self.cli("start", "newsletter", "p1")
        self.assertIn("not finished", self.cli("check", "newsletter", rc=1).stdout)

    def test_agents_finishing_together_keep_the_ledger_whole(self):
        self.plan(split(5))
        self.cli("approve", "newsletter")
        for i in range(1, 6):
            self.cli("start", "newsletter", "p%d" % i)
        threads = [threading.Thread(target=self.cli, args=("finish", "newsletter", "p%d" % i, "--result", "r%d" % i))
                   for i in range(1, 6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([p["state"] for p in self.state()["parts"]], ["done"] * 5)


class Metadata(unittest.TestCase):
    def test_frontmatter_and_openai_yaml(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: chief-of-staff\n"))
        y = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("$chief-of-staff", y)
        self.assertIn("allow_implicit_invocation: false", y)
        short = [l for l in y.splitlines() if "short_description" in l][0].split('"')[1]
        self.assertTrue(25 <= len(short) <= 64, short)


if __name__ == "__main__":
    unittest.main()
