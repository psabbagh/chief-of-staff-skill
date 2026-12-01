# Chief of Staff

**You give it one big goal, and it sends a team of AI agents off in the background to work on
it.** It splits the goal into parts, shows you the plan, and on your go starts the agents all at
the same time, then brings their results together.

## 1. Install it

**Claude Code.** Open your computer's terminal and run these two commands, one at a time:

```bash
claude plugin marketplace add psabbagh/chief-of-staff-skill
```

```bash
claude plugin install chief-of-staff@chief-of-staff-skill
```

You can also type the same two lines inside Claude Code, starting with `/plugin` instead of
`claude plugin`.

**Codex.** In your terminal:

```bash
codex plugin marketplace add psabbagh/chief-of-staff-skill
```

```bash
codex plugin add chief-of-staff@chief-of-staff-skill
```

Then start a new Claude Code or Codex session so it picks up the skill.

## 2. Paste this first

```text
My goal: plan a two-day team offsite for 8 people in Lisbon in March. Split it and show me the plan first.
```

Later: *Where does the offsite goal stand?*

## What happens

1. It splits the goal into parts that can each be done on their own, at the same time.
2. It shows you the split: each part, what its agent will do and what it will bring back.
   Nothing starts until you say go.
3. It starts the agents in the background, all at once, at most 5 at a time by default
   (`CHIEF_OF_STAFF_MAX_AGENTS` changes it). Extra parts wait for a free slot.
4. Agents never send, post, buy, delete or change an account. Anything like that is prepared
   and held until you say yes to that exact step.
5. When they are back, a check confirms from the recorded times that they really ran at the
   same time, and you get one short brief: what each found, what is done, what is yours to
   decide.
6. Each goal keeps its notes (the split, results, done and next) in `~/chief-of-staff/<goal>/`,
   so a later session picks it up.

## Works in

| Where | Status |
|---|---|
| Claude Code | Tested: showed the split and waited; on go, 4 background agents at the same time (Agent tool); the invite was held for a yes |
| Codex | Tested: the same with its own agents (`spawn_agent`); a part waited for a free slot when the cap was reached |
| Claude apps | Not supported: it needs background agents and a folder that lasts between sessions |
| ChatGPT | Not tested yet |

## What it needs

- Claude Code (a paid Claude plan) or Codex (a ChatGPT plan that includes it). Each agent uses
  your plan's usage like any other session.
- Python 3.9 or later. Nothing else to install.
- No API keys and no accounts.

## Uninstall

```bash
claude plugin uninstall chief-of-staff@chief-of-staff-skill
```

```bash
codex plugin remove chief-of-staff@chief-of-staff-skill
```

## For developers

The skill is in [`skills/chief-of-staff/`](skills/chief-of-staff/). Tests use only the standard library:

```bash
python3 -m unittest discover -s skills/chief-of-staff/tests
```

```bash
python3 -m unittest discover -s tests
```

## License

MIT. See [LICENSE](LICENSE).
