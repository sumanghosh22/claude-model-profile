# Claude Model Profile

<p align="center"><img src="https://raw.githubusercontent.com/sumanghosh22/claude-model-profile/main/docs/flow.svg" alt="Opus plans, Sonnet builds, Opus designs tests, tests run, Opus reviews" width="900"></p>

> Unofficial. Not affiliated with or endorsed by Anthropic.

**The right Claude model for each job, and no code change called "done" until it is planned, tested and reviewed, or you are told what is missing.**

A profile for [Claude Code](https://claude.com/claude-code). Opus thinks, Sonnet builds, Haiku searches, so the cheaper models do most of the work. Your commands and habits stay the same.

## Install

Needs Claude Code (with access to Opus, Sonnet and Haiku), Python 3.10+, macOS or Linux.

```bash
curl -fsSLO https://github.com/sumanghosh22/claude-model-profile/releases/latest/download/install-claude-model-profile.sh
bash install-claude-model-profile.sh
```

Then **restart Claude Code**, open a **new conversation**, and type `/model-profile`. It should say `ON`.

Options: `--extract DIR` (read the source, install nothing), `--friendly`, `status`, `uninstall`. Other ways to install, checksum and signature checks, Linux notes: [docs/INSTALL.md](https://github.com/sumanghosh22/claude-model-profile/blob/main/docs/INSTALL.md).

## What it does

| Model | Does |
|---|---|
| **Opus** | Plans, designs the tests, reviews each code change |
| **Sonnet** | Writes the code |
| **Haiku** | Searches the codebase, reads logs |

For a code change you ask for, Claude follows this order:

```
Opus plans  →  Sonnet builds  →  Opus designs tests  →  tests run  →  Opus reviews  →  fix, review again
```

- **Only your work is reviewed.** Files that arrive by `git pull`, merge, rebase or checkout are not counted as your work (conflicts you resolve are). If git history cannot tell, everything is counted.
- **Questions get no plan, test design or review.** An answer that claims a check passed is still compared with what actually ran.
- **It never traps you.** After three requests it lets Claude finish and says what is unreviewed.
- **Hard tasks get more thinking.** Security, billing, auth, migrations and production issues usually run Opus at high effort.
- **Secrets are caught.** New code is scanned for real key formats before a task can finish.

How each part works: [docs/HOW-IT-WORKS.md](https://github.com/sumanghosh22/claude-model-profile/blob/main/docs/HOW-IT-WORKS.md).

## Daily use

| You want | Type |
|---|---|
| Check it is on | `/model-profile` |
| Switch on or off | `/model-profile on` · `/model-profile off` |
| A hard task, step by step | `/complex <task>` |
| Maximum thinking for one message | add `ultrathink` |
| Fix a wrong model | `/model-profile repair`, then restart |

Choosing a model with `/model` switches routing off and keeps your choice.

## Cost

Built to spend less on routine work:

- **Cheaper models do the bulk.** Sonnet writes the code, Haiku searches and reads logs. Opus is used where a mistake costs most: plans, test design, reviews.
- **Questions stay light.** They get no plan, test design or review.
- **Thinking is sized by a local check.** No model call, no extra tokens. Only hard tasks get more.
- **The safety net costs tokens.** The Opus plan, test design and review add to every code change.

## Privacy and safety

- Nothing about you or your work is sent anywhere. Its only network use is the daily signed update download. Your messages are never stored.
- Every hook fails open: a problem in the tool can never block you from working.
- Updates install themselves once a day (major versions are only announced), only from a release signed by the maintainer's key. Turn off with `/model-profile auto-update-off`. Details: [SECURITY.md](https://github.com/sumanghosh22/claude-model-profile/blob/main/SECURITY.md).
- What it changes in `~/.claude`: [docs/TROUBLESHOOTING.md](https://github.com/sumanghosh22/claude-model-profile/blob/main/docs/TROUBLESHOOTING.md#what-it-changes-on-your-machine).

## Problems

See [docs/TROUBLESHOOTING.md](https://github.com/sumanghosh22/claude-model-profile/blob/main/docs/TROUBLESHOOTING.md), or [open an issue](https://github.com/sumanghosh22/claude-model-profile/issues).

## Uninstall

```bash
bash install-claude-model-profile.sh uninstall    # from a clone: ./install.sh uninstall
```

Switches routing off first and restores your settings. It removes only what it installed.

## Contributing

`make tools && make check`. See [CONTRIBUTING.md](https://github.com/sumanghosh22/claude-model-profile/blob/main/CONTRIBUTING.md). License: [MIT](https://github.com/sumanghosh22/claude-model-profile/blob/main/LICENSE).
