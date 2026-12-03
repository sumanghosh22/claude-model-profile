# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/). Versioning: [SemVer](https://semver.org/).

## [1.13.1] - 2026-12-03

The flow (Opus plans, Sonnet builds, Opus designs every test, Opus reviews, fix, review again) now runs only for work you asked Claude to do.

### Fixed
- **A `git pull` no longer starts a review.** Files that arrive by pull, merge, rebase, checkout, switch, reset or cherry-pick are not your task's work. The gate now reads HEAD's reflog and counts only the commits made during the task, what is left uncommitted, and files the task itself edited. A merge commit counts only for the files it resolved (combined diff). A pull alone changes nothing to review and spends no review request. If git cannot tell (no reflog, expired entries, more than 20 own steps), the gate falls back to counting everything, as before. A state file holding a malformed or option-like commit id is ignored and never reaches git.
- **A finished background agent no longer reads as a new task.** Agent calls run in the background: the call's own result is only a "launched" stub, and the real report arrives later as a message. The gate used to treat the stub as a finished review or plan, and every report as a new prompt that reset the review counter, so Claude was told to review again and again. The stub is now ignored; the real report is matched to its call by agent id. While a reviewer or test designer is still running the gate waits instead of asking again (and spends no request). A report or task notification no longer starts a new task, resets the state or triggers triage. This includes the notification row Claude Code writes when the main agent is idle: it is a plain user row with no `isMeta` flag, recognised by its origin (found in the Opus review; real transcripts were checked).
- **A conflict you fix during a rebase, cherry-pick or `pull --rebase` is still reviewed.** The replayed steps are not your commits, but a file you edited in the task that shows up in them counts.
- **A review round stays inside your task.** The review request now says: the review covers every file the task changed, the reviewer may read other files for context, fix only findings your change caused; a finding in any other file goes in the final answer for you to decide and is never edited.
- Reading the reflog never runs a signature program (`--no-show-signature`), whatever the repository's `log.showSignature` and `gpg.program` say.

### Notes
- Known limits: edits made only through shell commands before a message you type mid-task are not seen; a file edited and committed before such a message is not counted; a rebase whose conflicts are fixed only by shell commands is not counted; the reflog read can take up to 42 git calls of 5 seconds each in the worst case; a task that edited a file and then replays more than 20 commits (rebase, cherry-pick range) falls back to counting everything; a file edited and later undone that upstream also changed is counted when a rebase replays it (over-reports, never under-reports); a message you type that begins with an automatic marker (`<agent-message`, `<task-notification>`) is treated as automatic; more than 2,000 dirty files are not tracked individually.
- The reflog is read in memory; only counts, never paths or commit subjects, are logged.

## [1.13.0] - 2026-11-30

### Added
- **Opus plans before any code is written.** A new `PreToolUse` hook refuses the first code edit of a task until an Opus plan exists: the new `routing-planner` agent, an earlier `deep-reasoner` analysis, or a plan approved in plan mode. A plan counts only once its answer is back and the call was not run in the background, so an edit cannot start in parallel with its own plan. Docs and throwaway scratch files are exempt. Refusals are counted per assistant message (edits sent together are one attempt); after 3 the gate lets work continue and says so once. A missing or unreadable transcript, a busy lock or any error never blocks an edit.
- **Opus designs the tests.** A new `routing-test-designer` agent lists every scenario (normal path, boundaries, invalid input, every failure path, concurrency, security, backward compatibility, regressions) with the expected result and a suggested test name, ending with a `SCENARIOS:` line. The review gate asks for it when code files changed (not for tests-only or docs-only changes), before the checks and the review, and tells Claude to give the reviewer the table. Both reviewers compare their own scenario list with it; a scenario with no test is a major finding.
- **Reviews cover what changed after them.** A review given before later edits (for example the tests written after the design) no longer counts; approval needs `VERDICT: APPROVE`, a result with no verdict is not an approval, and a review that failed or ran in the background is not a review.
- **A clear notice when routing is off.** After you choose a model with `/model`, routing switches itself off and, until now, nothing said so. A separate `off-notice` hook, registered at that moment (automatic off removes every routing hook), tells each conversation once, at its start or on its first message. `on`, a deliberate `off` and uninstall remove it.
- The standards now state the workflow: plan with `routing-planner`, build, design tests with `routing-test-designer`, review.

### Fixed
- **The review gate missed most of the work.** It judged "files changed" from the git repository of the folder Claude was opened in, so edits in any other folder or repository (other projects, worktrees under /tmp, folders without git) were never reviewed. In 7 days of the author's real use: 1,212 code-editing turns, 16 reviewed by Opus, plan mode used in 9. The gate now counts every file edited in any folder, including its secret scan and size, except throwaway scratch files in temp folders no git repository tracks (`CLAUDE_MODEL_PROFILE_SCRATCH_ROOTS` changes which folders those are) and Claude Code's own data (memory notes, plan files, task lists).
- Edits that were refused or failed are no longer counted as changes. A file edited in another git repository is scanned only for the lines added, not its old content. Rules that look at a path (risky name, test file, fixture) use the path inside the project, so a parent folder called `auth/` or `tests/` no longer decides them. One file spelled two ways is listed once. Special files (named pipes, devices) and files over 8 MiB cannot hold a hook. One path outside the repository used to make git refuse the whole diff; fixed. `requirements.txt` and `CMakeLists.txt` are no longer treated as documents.
- The gate gives up after 3 requests (was 2), since it now covers design, checks, review and a fix round.
- **A review by `deep-reasoner` can now approve.** It is picked for risky or large changes but was never told to write the `VERDICT:` line the gate reads; its prompt and the gate's request now both ask for it. A quoted earlier verdict no longer wins over the final one (the last `VERDICT:` line counts, in any case), and the usage scorecard now uses the same approval rule as the gate.
- Writing a memory note, plan file or scratch script after a review no longer makes the gate ask for another review or another check.
- Each conversation has its own small lock for its state file, and the transcript is read before the lock is taken, so a long task in one conversation can never delay or skip the plan gate in another. The Stop gate's state writes use the same lock.
- `/model-profile off` typed after routing went off by itself now also stops the notices (it used to say "already OFF" and leave the notice hook behind). A damaged conversation file can no longer hide the "Routing switched OFF" message.
- A one-line edit to a long file in another repository is sized by the lines changed, not the file length. File names with spaces, `diff.mnemonicPrefix` or `diff.noprefix` repositories and glob characters in names no longer make old content look newly added. Names such as `dev-requirements.txt`, `requirements/base.txt`, `notice_service.py` or `authors.py` are no longer treated as documents. Uninstall removes the per-conversation lock files.
- `status` reports the plan-gate hook as missing when it sits in a hook group for other tools (where it would never fire), and `repair` moves it.
- The installer's unpack step no longer prints a harmless Python "BrokenPipe" message while reporting a damaged file.

### Notes
- Edits made through shell commands (`sed`, scripts) are not seen by the plan gate or the transcript check.
- The plan must be in the same task (message) as the edit. After "yes, go ahead" in a new message, Claude calls the planner again; that costs one extra Opus call.
- The agents are named `routing-planner` and `routing-test-designer` so they can never collide with an agent of your own. A shipped agent whose name you already use is skipped and logged.
- Upgrading installs the two new agents and registers the new hook automatically; teammates on 1.11.0 or later get it within a day.

## [1.12.0] - 2026-11-26

### Changed
- **Every finished change is reviewed by Opus at high effort.** `code-reviewer` moved from medium to high effort (and up to 30 turns); `deep-reasoner` already ran at high.
- **Everyday work runs at high effort.** The profile's default effort moved from medium to high, so code is written with more thought, not only reviewed with it. Installs upgraded while routing is on move the old `medium` to `high` (a value you chose yourself is kept), and `off` still restores what you had before routing. Costs more tokens and replies take longer.
- **Every scenario must have a test.** Both reviewers now list every scenario the change can meet (the normal path, boundaries, invalid or hostile input, every failure path, repeated or concurrent calls, security and authorisation, backward compatibility, a regression test per fixed bug) with the test that covers it. Any scenario without a test is a major finding, so the review gate sends the change back until it has one. The gate's request says so, and an eighth default standard asks for it in every task.

### Fixed
- **Upgrades now reach the helper agents and skills.** Their copies in `~/.claude/agents` and `~/.claude/skills` were made only by `on`, so an update (automatic or by hand) never changed them until routing was switched off and on. The installer now refreshes them while routing is on: unedited copies get the new content, new files are added where nothing of yours has the name, files no longer shipped are removed; a copy you edited, linked, made unreadable or deleted is never touched (and a deleted one never comes back). A refresh cut off midway repairs itself on the next install; if the refresh cannot run at all, the hooks are still registered and the failure is reported. An independent Opus review found 2 major and 4 minor problems in the first version; all are fixed. 19 tests cover each case, and each of the 12 guards was removed in turn to confirm a test fails.

## [1.11.0] - 2026-11-25

### Added
- **Automatic, signed updates.** Once a day, in the background, an install checks the latest release and installs it, so you get each new version without doing anything; the next conversation shows one line, "updated to X", with a link to what changed. A conversation never waits for the network, and updates keep working while routing is off.
- **Every release is signed** (Ed25519, `ssh-keygen -Y sign`), and the signed installer states its own version. Before anything runs, the signature must verify against the key shipped in `src/channel/update-channel.json`, and the signed version must equal the release tag, be newer than the installed one and keep the major version. Refused, never run: unsigned or re-signed releases, an old signed installer replayed under a newer tag (no downgrades), a major version slipped in under a minor tag, oversized files, non-HTTPS links or redirects, a damaged channel file. Each refusal is shown once; offline is silent.
- New major versions are announced, never installed automatically.
- `/model-profile update`, `update-check`, `auto-update-on`, `auto-update-off`; `status` shows the update state. `CLAUDE_MODEL_PROFILE_NO_AUTO_UPDATE=1` also switches it off.
- **Upgrades register new hooks.** Installing over an older version now adds any hook the new version needs, without `off` and `on`; it writes nothing when nothing is missing.
- `build_bundle.py --sign KEY` signs a release build.

### Upgrading
- From 1.10.0 or earlier, run the one-file installer once more; from then on updates are automatic.

### Verified
- Two independent security reviews found 19 problems before release (among them: the version was checked only after the installer ran; upgrades by hand never registered the hook; switching routing off stopped updates; a stalled server could hold up a conversation start; an uninstall during an update could be undone; a busy settings lock could fail an update). All are fixed, each with a test.
- The updater tests drive real signed releases from a local server: tampered, re-signed, unsigned, replayed, oversized, redirected, cut short, stalled, offline and concurrent. 38 safety checks were each removed in turn, and every removal made a test fail.
- A real upgrade, from an installed 1.11.0 to a release signed with the real key, was driven end to end.

## [1.10.0] - 2026-11-25

### Added
- **Every task is checked after it finishes.** The final answer is compared with what actually ran in that turn: tests said to pass although the last check of the turn failed are sent back once (any task); in critical work, facts about data or production with no tool run and no "not verified" are sent back once; "I verified" claims with no tool at all get a free notice. Never a loop, never logged, fails open.
- A seventh default standard: every answer says what was verified and how, and what was not.

### Fixed
- **The review gate could time out in long sessions.** It read the whole transcript (a 1.5 GB transcript took about 37 s and 7.7 GB, against a 30 s hook limit). It now reads only the end, backwards, each byte once, capped at 128 MiB: about 0.02 s, and about 1 s in the worst case.
- Conversation memory is now 2 hours and 8 messages. "fix", "cause", "why", "plan", "risk", "impact" and "roll back" keep the level only in a question; a new instruction about something else drops a level.
- Hardened after an independent review: strict read cap, one transcript parse per stop, odd transcript entries and tampered state files can no longer break or bypass the check.

## [1.9.0] - 2026-11-25

### Added
- **Investigations are recognised.** Databases, queries, indexes or production together with slow, faster, latency, query plan, rows examined or "find the solution" are sized critical (Opus); those words alone are complex. `check`, `verify`, `analyse`, `diagnose`, `inspect` and `examine` count as actions.
- **Conversations are remembered**, so short follow-ups ("code was correct you mean?") keep the stakes of the work they follow; generic follow-ups drop one level; closing words end it.
- **Evidence discipline in both effort skills**: say where each number came from, mark inferences, re-read raw logs and query plans before concluding. `critical-work` now also covers conclusions drawn from production data, even when the message is only a question.

## [1.8.2] - 2026-11-24

First public release.

### Features
- **Model routing** for Claude Code: Opus plans, Sonnet does the work, Haiku searches and reads logs (`opusplan` plus helper agents). One command to switch on or off; `off` restores your previous settings exactly.
- **Automatic switch-off** when you pick a model yourself with `/model`.
- **Effort follows the task.** Each message is sized locally (no model call): routine work stays on Sonnet at medium effort, complex work uses the `deep-work` skill (high effort), risky work uses the `critical-work` skill (Opus, high effort).
- **Review gate.** A task that changed files cannot finish until a test, lint, type-check or build command passed after the last edit, an Opus reviewer has approved the change, and the added lines contain no secrets. It never traps a session: after two requests it lets Claude finish and says what is missing.
- **Your standards ride along**: a short, editable rules file is added to every new conversation.
- `/complex` for hard tasks, step by step.
- A single-file installer (`install-claude-model-profile.sh`): one command installs and switches routing on.

### Quality
- Strict-typed, lint-clean, standard library only; end-to-end tests run the real tools in a throwaway home folder; CI on macOS and Linux with Python 3.10 and 3.13.
