#!/usr/bin/env python3
"""chief-of-staff: the ledger behind one big goal split into parts that background agents work on at
the same time. It keeps the split, who is running, the results, what is done and what is next, so a
later session can pick the goal up, and it enforces the rules the agents must follow.

Python 3.9+, standard library only, no network.

    $CHIEF_OF_STAFF_HOME (default ~/chief-of-staff)
      <goal-slug>/
        plan.json        the goal, the parts, each part's state and times, approvals
        notes.md         the split, results, done and next, rewritten on every change
        results/<part>.md

Commands:
    plan GOAL --file SPLIT.json [--max N]   record the split (nothing starts yet) and print it
    approve GOAL                             the person said go to the split
    launch GOAL                              the parts to start now (up to the cap), with each agent's brief
    start GOAL PART                          an agent claims a slot (refused when the cap is reached)
    finish GOAL PART (--result TEXT | --result-file F) [--failed]
    release GOAL PART --yes-from TEXT        the person approved the outward step held in this part
    next GOAL --add TEXT                     record a next step
    status GOAL | list | check GOAL          check: all done, ran at the same time, never above the cap

Max agents at once: --max on plan, else $CHIEF_OF_STAFF_MAX_AGENTS, else 5.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import time
import unicodedata

DEFAULT_MAX = 5
OUTWARD = re.compile(
    r"\b(send|sends|sending|email|e-mail|dm|message (?:them|him|her|the)|reply to|post|posts|posting|publish|"
    r"tweet|upload|buy|buys|purchase|order|pay|pays|payment|book|subscribe|sign up|delete|deletes|remove|"
    r"cancel|unsubscribe|merge|deploy|push|transfer|invite|submit)\b", re.I)


class CosError(Exception):
    pass


# ---------------------------------------------------------------- files

def home() -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get("CHIEF_OF_STAFF_HOME") or "~/chief-of-staff"))


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60].strip("-")
    if not slug:
        raise CosError("cannot make a folder name from %r" % text)
    return slug


def goal_dir(goal: str) -> str:
    return os.path.join(home(), slugify(goal))


def stamp() -> str:
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def load(goal: str) -> dict:
    path = os.path.join(goal_dir(goal), "plan.json")
    if not os.path.exists(path):
        raise CosError("no goal %r in %s (record its split with: cos.py plan)" % (goal, home()))
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(g: dict) -> None:
    d = os.path.join(home(), g["slug"])
    os.makedirs(os.path.join(d, "results"), exist_ok=True)
    g["updated"] = stamp()
    tmp = os.path.join(d, "plan.json.%d.tmp" % os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(g, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, os.path.join(d, "plan.json"))
    with open(os.path.join(d, "notes.md"), "w", encoding="utf-8") as f:
        f.write(notes(g))


class Lock:
    """Agents finish at the same moment; one writer at a time keeps plan.json whole."""

    def __init__(self, goal: str):
        self.path = os.path.join(goal_dir(goal), ".lock")

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        deadline = time.time() + 30
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                try:
                    age = time.time() - os.path.getmtime(self.path)
                except FileNotFoundError:
                    continue
                if time.time() > deadline or age > 60:
                    try:
                        os.remove(self.path)  # a crashed writer left it behind
                    except FileNotFoundError:
                        pass
                    continue
                time.sleep(0.05)

    def __exit__(self, *exc):
        os.close(self.fd)
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass


def part_of(g: dict, pid: str) -> dict:
    for p in g["parts"]:
        if p["id"] == pid:
            return p
    raise CosError("goal %r has no part %r (parts: %s)" % (g["goal"], pid, ", ".join(p["id"] for p in g["parts"])))


def running(g: dict) -> list:
    return [p for p in g["parts"] if p["state"] == "running"]


# ---------------------------------------------------------------- notes.md

def notes(g: dict) -> str:
    out = ["# %s" % g["goal"], "",
           "Folder: %s. Max agents at once: %d. Split approved: %s." %
           (os.path.join(home(), g["slug"]), g["max_agents"], g["approved"] or "not yet"), "",
           "## Split", ""]
    for p in g["parts"]:
        out.append("- **%s** (%s)%s: %s Returns: %s" % (p["id"], p["state"], " [outward step held for approval]"
                                                         if p["outward"] and not p.get("released") else "",
                                                         p["task"], p["returns"]))
    out += ["", "## Results", ""]
    done = [p for p in g["parts"] if p["state"] in ("done", "failed")]
    for p in done:
        out.append("### %s (%s, %s to %s)" % (p["id"], p["state"], p["started"], p["finished"]))
        out.append("")
        out.append(p.get("summary") or "")
        out.append("")
        out.append("Full result: results/%s.md" % p["id"])
        out.append("")
    if not done:
        out += ["Nothing back yet.", ""]
    out += ["## Done", ""]
    out += ["- %s: %s" % (p["id"], p["title"]) for p in g["parts"] if p["state"] == "done"] or ["- Nothing yet."]
    out += ["", "## Next", ""]
    nxt = []
    for p in g["parts"]:
        if p["state"] == "waiting":
            nxt.append("Start %s when a slot frees up." % p["id"])
        elif p["state"] == "running":
            nxt.append("Waiting on %s (running since %s)." % (p["id"], p["started"]))
        elif p["state"] == "failed":
            nxt.append("Look at why %s failed; rerun or drop it." % p["id"])
        elif p["outward"] and not p.get("released"):
            nxt.append("Ask for a yes before the outward step in %s: %s" % (p["id"], p.get("outward_step") or p["task"]))
    nxt += g.get("next", [])
    if not g["approved"]:
        nxt.insert(0, "Show the split and wait for a go before starting anything.")
    out += ["- " + n for n in nxt] or ["- Nothing left. The goal is done."]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- commands

def validate_split(split: dict) -> list:
    problems = []
    parts = split.get("parts") or []
    if len(parts) < 2:
        problems.append("a split needs at least 2 parts that can run at the same time")
    ids = [str(p.get("id", "")) for p in parts]
    if len(set(ids)) != len(ids):
        problems.append("part ids must be unique")
    for p in parts:
        pid = p.get("id", "?")
        if not re.match(r"^[a-z0-9][a-z0-9-]{0,39}$", str(pid)):
            problems.append("part id %r: use lowercase letters, digits and dashes" % pid)
        for k in ("title", "task", "returns"):
            if not str(p.get(k, "")).strip():
                problems.append("part %s has no %r" % (pid, k))
        if p.get("depends_on") or p.get("after"):
            problems.append("part %s depends on another part; parts run at the same time, so fold it into the "
                            "part it waits on or do it after the results come back" % pid)
        hit = OUTWARD.search(" ".join(str(p.get(k, "")) for k in ("title", "task")))
        if hit and "outward" not in p:
            problems.append("part %s mentions %r: say \"outward\": true (it reaches the outside world: sending, "
                            "posting, buying, deleting...) or \"outward\": false (it only drafts or reads)" %
                            (pid, hit.group(0)))
        if p.get("outward") and not str(p.get("outward_step", "")).strip():
            problems.append("part %s is outward: name the held step in \"outward_step\" (what will wait for a yes)" % pid)
    if not str(split.get("goal", "")).strip():
        problems.append("the split has no 'goal'")
    return problems


def print_split(g: dict) -> None:
    print("Goal: %s" % g["goal"])
    print("%d parts, run by background agents at the same time, at most %d at once%s:" %
          (len(g["parts"]), g["max_agents"], " (the rest wait for a slot)" if len(g["parts"]) > g["max_agents"] else ""))
    for i, p in enumerate(g["parts"], 1):
        print("%d. %s [%s]" % (i, p["title"], p["id"]))
        print("   Does: %s" % p["task"])
        print("   Returns: %s" % p["returns"])
        if p["outward"]:
            print("   Held for your yes: %s" % p["outward_step"])


def cmd_plan(a) -> None:
    with open(os.path.expanduser(a.file), encoding="utf-8") as f:
        split = json.load(f)
    problems = validate_split(split)
    if problems:
        raise CosError("split not recorded:\n- " + "\n- ".join(problems))
    slug = slugify(a.goal)
    if os.path.exists(os.path.join(home(), slug, "plan.json")):
        old = load(a.goal)
        if old["approved"]:
            raise CosError("goal %r already has an approved split; pick another name or remove %s" %
                           (a.goal, os.path.join(home(), slug)))
    cap = a.max or int(os.environ.get("CHIEF_OF_STAFF_MAX_AGENTS") or DEFAULT_MAX)
    if cap < 1:
        raise CosError("max agents must be at least 1")
    g = {"goal": split["goal"], "slug": slug, "created": stamp(), "updated": stamp(), "max_agents": cap,
         "approved": None, "next": [], "parts": []}
    for p in split["parts"]:
        g["parts"].append({"id": p["id"], "title": p["title"], "task": p["task"], "returns": p["returns"],
                           "outward": bool(p.get("outward")), "outward_step": p.get("outward_step", ""),
                           "state": "waiting", "started": None, "finished": None, "t0": None, "t1": None,
                           "summary": "", "released": None})
    save(g)
    print_split(g)
    print("\nRecorded in %s. Nothing has started. Show this split and wait for a go, then: cos.py approve %s" %
          (os.path.join(home(), slug), slug))


def cmd_approve(a) -> None:
    with Lock(a.goal):
        g = load(a.goal)
        g["approved"] = stamp()
        save(g)
    print("Split approved for %s. Next: cos.py launch %s" % (g["goal"], g["slug"]))


def brief(g: dict, p: dict, script: str) -> str:
    lines = [
        "You are one of several agents working at the same time on: %s" % g["goal"],
        "Your part (%s): %s" % (p["id"], p["task"]),
        "Return: %s" % p["returns"],
        "First run: python3 %s start %s %s" % (script, g["slug"], p["id"]),
        "When done, write your full result to a file and run: python3 %s finish %s %s --result-file <file>"
        % (script, g["slug"], p["id"]),
        "If you cannot finish, run finish with --failed and say why in the result.",
        "Never do anything that reaches the outside world: no sending, emailing, messaging, posting, publishing, "
        "buying, paying, booking, deleting or changing accounts. Draft it and put the draft in your result.",
    ]
    if p["outward"]:
        lines.append("This part ends in an outward step that is held for the person's yes: %s. Prepare it fully "
                     "and stop before doing it." % p["outward_step"])
    return "\n".join(lines)


def cmd_launch(a) -> None:
    g = load(a.goal)
    if not g["approved"]:
        raise CosError("the split has not been approved yet: show it and wait for a go, then run cos.py approve")
    free = g["max_agents"] - len(running(g))
    waiting = [p for p in g["parts"] if p["state"] == "waiting"]
    batch = waiting[:max(free, 0)]
    if not waiting:
        print("Nothing waiting. %d running." % len(running(g)))
        return
    if not batch:
        print("All %d slots are busy; %d parts wait. Launch again after an agent finishes." % (g["max_agents"], len(waiting)))
        return
    script = os.path.abspath(__file__)
    print("Start these %d agents now, all at once in the background (one message, not one after another)%s:\n" %
          (len(batch), "; %d more wait for a slot" % (len(waiting) - len(batch)) if len(waiting) > len(batch) else ""))
    for p in batch:
        print("=== AGENT %s ===" % p["id"])
        print(brief(g, p, script))
        print()


def cmd_start(a) -> None:
    with Lock(a.goal):
        g = load(a.goal)
        if not g["approved"]:
            raise CosError("the split has not been approved; nothing may start")
        p = part_of(g, a.part)
        if p["state"] == "running":
            print("%s is already running (since %s)" % (p["id"], p["started"]))
            return
        if p["state"] != "waiting":
            raise CosError("part %s is %s, not waiting" % (p["id"], p["state"]))
        if len(running(g)) >= g["max_agents"]:
            raise CosError("all %d slots are busy; part %s waits until an agent finishes" % (g["max_agents"], p["id"]))
        p["state"], p["started"], p["t0"] = "running", stamp(), time.time()
        save(g)
    print("Started %s (%d of %d slots in use)" % (p["id"], len(running(g)), g["max_agents"]))


def cmd_finish(a) -> None:
    if a.result_file:
        with open(os.path.expanduser(a.result_file), encoding="utf-8") as f:
            text = f.read()
    else:
        text = a.result or ""
    if not text.strip():
        raise CosError("an empty result; say what you found or why it failed")
    with Lock(a.goal):
        g = load(a.goal)
        p = part_of(g, a.part)
        if p["state"] != "running":
            raise CosError("part %s is %s; only a running part can finish (run start first)" % (p["id"], p["state"]))
        path = os.path.join(home(), g["slug"], "results", p["id"] + ".md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text if text.endswith("\n") else text + "\n")
        first = next((l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")), "")
        p["state"] = "failed" if a.failed else "done"
        p["finished"], p["t1"], p["summary"] = stamp(), time.time(), first[:300]
        save(g)
        waiting = [q["id"] for q in g["parts"] if q["state"] == "waiting"]
    print("%s %s; result in %s" % (p["id"], p["state"], path))
    if waiting:
        print("A slot is free: launch the next waiting part (%s) with cos.py launch %s" % (", ".join(waiting), g["slug"]))


def cmd_release(a) -> None:
    with Lock(a.goal):
        g = load(a.goal)
        p = part_of(g, a.part)
        if not p["outward"]:
            raise CosError("part %s has no outward step" % p["id"])
        if p["state"] != "done":
            raise CosError("part %s is %s; the outward step waits until its preparation is done" % (p["id"], p["state"]))
        p["released"] = {"date": stamp(), "yes": a.yes_from}
        save(g)
    print("Recorded the yes for %s: %s. Do exactly that step, nothing more." % (p["id"], p["outward_step"]))


def cmd_next(a) -> None:
    with Lock(a.goal):
        g = load(a.goal)
        g.setdefault("next", []).append(a.add)
        save(g)
    print("Added to next: %s" % a.add)


def cmd_status(a) -> None:
    g = load(a.goal)
    counts = {}
    for p in g["parts"]:
        counts[p["state"]] = counts.get(p["state"], 0) + 1
    print("%s: %s" % (g["goal"], ", ".join("%d %s" % (v, k) for k, v in sorted(counts.items()))))
    print(notes(g))


def cmd_list(a) -> None:
    root = home()
    rows = []
    for n in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if os.path.exists(os.path.join(root, n, "plan.json")):
            with open(os.path.join(root, n, "plan.json"), encoding="utf-8") as f:
                g = json.load(f)
            done = sum(1 for p in g["parts"] if p["state"] == "done")
            rows.append("%s: %s (%d of %d parts done, updated %s)" % (n, g["goal"], done, len(g["parts"]), g["updated"]))
    print("\n".join(rows) if rows else "No goals yet in %s" % root)


def overlap_report(g: dict) -> tuple:
    spans = [(p["t0"], p["t1"]) for p in g["parts"] if p["t0"] and p["t1"]]
    events = sorted([(t0, 1) for t0, _ in spans] + [(t1, -1) for _, t1 in spans], key=lambda e: (e[0], e[1]))
    live = peak = 0
    for _, d in events:
        live += d
        peak = max(peak, live)
    return peak, len(spans)


def cmd_check(a) -> int:
    g = load(a.goal)
    problems = []
    if not g["approved"]:
        problems.append("the split was never approved")
    left = [p["id"] for p in g["parts"] if p["state"] not in ("done", "failed")]
    if left:
        problems.append("not finished: " + ", ".join(left))
    peak, n = overlap_report(g)
    if n >= 2 and peak < 2:
        problems.append("the parts ran one after another (never more than 1 at once); they must run at the same time")
    if peak > g["max_agents"]:
        problems.append("%d agents ran at once, above the cap of %d" % (peak, g["max_agents"]))
    for p in g["parts"]:
        if p["outward"] and p.get("released") is None:
            print("Held for a yes: %s - %s" % (p["id"], p["outward_step"]))
    if problems:
        print("FAIL " + g["slug"])
        for pr in problems:
            print("- " + pr)
        return 1
    print("PASS %s: %d parts finished, up to %d agents at once (cap %d)" % (g["slug"], n, peak, g["max_agents"]))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="The ledger behind a goal split across background agents.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("plan"); s.add_argument("goal"); s.add_argument("--file", required=True)
    s.add_argument("--max", type=int)
    for name in ("approve", "launch", "status", "check"):
        sub.add_parser(name).add_argument("goal")
    s = sub.add_parser("start"); s.add_argument("goal"); s.add_argument("part")
    s = sub.add_parser("finish"); s.add_argument("goal"); s.add_argument("part")
    s.add_argument("--result"); s.add_argument("--result-file"); s.add_argument("--failed", action="store_true")
    s = sub.add_parser("release"); s.add_argument("goal"); s.add_argument("part"); s.add_argument("--yes-from", required=True)
    s = sub.add_parser("next"); s.add_argument("goal"); s.add_argument("--add", required=True)
    sub.add_parser("list")
    a = ap.parse_args(argv)
    try:
        rc = globals()["cmd_" + a.cmd](a)
    except (CosError, OSError, ValueError) as e:
        print("chief-of-staff: %s" % e, file=sys.stderr)
        return 2
    return rc or 0


if __name__ == "__main__":
    sys.exit(main())
