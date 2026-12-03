# Troubleshooting and limits

## What it changes on your machine

- `~/.claude/settings.json`: `model` (set to `opusplan`), `effortLevel`, and hooks on five events (model change, session start, each message, before each file edit, and when Claude finishes). `off` restores what you had and removes exactly what `on` added. Your own settings and hooks are left alone. One more session-start hook, for automatic updates, is added at install, kept while routing is off, and removed by `uninstall`.
- `~/.claude/agents/`: six helper agents while routing is on: `Explore` (replaces the built-in one with a Haiku version), `log-reader`, `routing-planner`, `routing-test-designer`, `code-reviewer`, `deep-reasoner`.
- `~/.claude/skills/`: `deep-work` and `critical-work` while routing is on. It refuses to install if you already have a skill with either name.
- `~/.claude/commands/`: `/model-profile` and `/complex`.
- `~/.claude/bin/` and `~/.claude/model-profile/`: the tool itself, your standards file, a small on/off history log, a size-capped event log (events only, never message text) and per-conversation review state (cleaned up after a week).

Nothing about you or your work is sent anywhere. The hooks run in an isolated Python (`python3 -I`) and fail open: a problem in the tool can never block you from working.

**The one network use: updates.** At most once a day, in the background, it downloads the latest release from GitHub (plain HTTPS `GET`s, no identifiers). It installs it only if the installer is signed by the maintainer's key and the signed file is the version the release claims; an unsigned, re-signed, replayed, oversized or non-HTTPS release is refused before anything runs, and you are told once. Offline, nothing happens. Switch it off with `/model-profile auto-update-off` (or `CLAUDE_MODEL_PROFILE_NO_AUTO_UPDATE=1`). Details: [SECURITY.md](../SECURITY.md).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `/model-profile` not found | Restart Claude Code after installing |
| Status says ON but the conversation uses another model | A model chosen in that conversation wins. Type `/model opusplan` there, or open a new conversation |
| Routing switched itself off | You picked a model with `/model`. `/model-profile on` switches it back on |
| Claude says "evidence check" and answers again | Intended: the answer claimed tests pass after a failed check, or stated facts about data in critical work without running anything. It asks once per message. |
| A notice says "no tool ran in this turn" | Claude claimed a check it did not run in that message. If it matters, ask it to run the check now. |
| "Model routing plan gate: no code is edited before an Opus plan exists" | Intended: Claude calls the `routing-planner` agent, then the edit goes through. After 3 refusals in one task it lets work continue. Docs and scratch files are never refused |
| "No Opus test design was seen for this change" | Intended: Claude calls `routing-test-designer`, writes one test per scenario and runs them. Tests-only or docs-only changes are exempt |
| "routing is OFF because a model was chosen with /model" | You picked a model, so nothing plans, designs tests or reviews. `/model-profile on` brings it back |
| Claude keeps asking for an Opus review | Intended after a change; let it run. After three requests it stops asking and tells you the change is unreviewed |
| Claude asks to run checks for a tiny change | Intended. If the project has no tests or lint, Claude says so and the request stops after three tries |
| A "possible secret" is just a test value | Put fixtures under `tests/` or name them `*.example`, or tell Claude it is deliberate: you get one warning, then it is only reported |
| `on` says "refusing to overwrite" a skill | You already have a skill named `deep-work` or `critical-work`. Rename yours and run `on` again |
| "settings.json changed while it was being updated" | Another program saved your settings at the same moment. Nothing was overwritten; run the command again |
| "do not run with sudo" | Run it as yourself |
| "an update was not installed: …" | A release failed a safety check (unsigned, wrong signature, version mismatch, too large, not HTTPS, or a file you edited). Nothing was changed; your version keeps working. If it is a file you edited, run the installer with `--force` to keep your copy as a backup |
| "… is a major update; it is not installed automatically" | Read the release notes, then `/model-profile update` |
| `status` says `auto-update: inactive` | The update hook is missing from your settings. Run `/model-profile auto-update-on`, then restart |
| "… was installed, but its hooks could not be registered" | Another program kept `settings.json` busy during the update. Run the one-file installer again |
| The installer says "an automatic update is being installed right now" | Wait a minute and run it again |

## Honest limitations

- Claude Code cannot switch the main model automatically for each message. Routing combines plan mode (`opusplan`), helper agents (the model decides when to call them) and the effort skills.
- The size check is keywords, not understanding. If a task is sized wrong, please [open an issue](https://github.com/sumanghosh22/claude-model-profile/issues) with the keywords (never paste private message text).
- The Opus review and the extra effort cost tokens. The savings come from Sonnet and Haiku doing most of the work.
