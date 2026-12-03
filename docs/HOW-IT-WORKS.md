# How it works

**Effort follows the task.** Each message is sized before Claude starts, using a local keyword check (no model call, no extra tokens, your message is never stored).

| Task | What runs |
|---|---|
| Questions, explanations, small edits | Sonnet at high effort |
| Debugging, refactors, multi-file changes, performance work, features | the `deep-work` skill: high effort for that message |
| Security, auth, billing and payments, migrations, production incidents, concurrency, or "still failing" | the `critical-work` skill: Opus at high effort for that message |

A question that only mentions billing or auth stays cheap. The check only suggests; Claude skips the skill if the task turns out to be simple.

**Investigations get Opus, and the conversation remembers.** Reading evidence about a database or a production system ("why is this query slow", "find the solution", "rows examined", "check the prod db") is sized critical, because a misread number is the costliest mistake. And a conversation about hard work stays hard: short follow-ups carry no keywords of their own, so for the next 2 hours (up to 8 messages) a follow-up about the same subject keeps the level, while a generic one ("then what should I do?") drops one level. Closing words ("ok", "thanks") and long silences end it. Only the level, a few keywords and a counter are remembered, never your messages. The two effort skills also tell Claude to say where every number came from, mark what it inferred, and re-read raw logs and query plans before concluding.

**The order every code change follows.** While routing is on:

1. **Opus plans first.** The first code edit of a task is refused until an Opus plan exists: the `routing-planner` agent, an earlier `deep-reasoner` analysis, or a plan you approved in plan mode. Docs and scratch files are exempt. A small change gets a three-line plan.
2. **Sonnet builds** to that plan.
3. **Opus designs the tests.** The `routing-test-designer` agent lists every scenario (normal path, boundaries, invalid input, failures, concurrency, security, backward compatibility, regressions); one test is written per scenario.
4. **Opus reviews.** The reviewer builds its own list and compares it with the designer's; a scenario without a test sends the change back, and it is fixed and reviewed again.

**A change cannot be finished until it is proven and reviewed.** When a task changed files, in any folder (not only the one Claude was opened in), Claude is asked for up to four things, in one message: an Opus test design, a passing check, an Opus review, and no secrets in new code. The last three are described below.

1. **A passing check.** A test, lint, type-check or build command must have run and passed *after the last edit*. Documentation-only changes are exempt.
2. **An Opus review.** Small changes go to `code-reviewer` (Opus, high effort); large or risky ones (auth, billing, payments, security, secrets, migrations, webhooks, over 150 lines or 8 files) go to `deep-reasoner` (Opus, high effort). A `CHANGES REQUIRED` verdict means fix and review again. Both reviewers also list every scenario the change can meet (normal path, boundaries, invalid input, failures, concurrency, security, backward compatibility, each bug fixed) with the test that covers it; any scenario without a test is a major finding, so the change is sent back until it has one.
3. **No secrets in new code.** The lines you added are scanned for real key formats (AWS, Stripe live, GitHub, GitLab, Slack, Google, Anthropic, OpenAI, private keys) and hard-coded passwords. Only file, line and kind are reported, never the value. Test fixtures are not flagged for passwords.

**Every task is checked after it finishes, not only code changes.** When Claude stops, its final answer is compared with what actually ran in that turn:

- It says tests or checks pass, but the last check of the turn **failed** → sent back once to fix it or say plainly that it fails. (Any task.)
- In critical work it states facts about data or production (numbers over 999, rows, keys, tables, queries) while **no tool ran** and without saying "not verified" or "inferred" → sent back once to verify with a read-only tool or label it honestly.
- It says "I verified / checked / ran…" or "tests pass" while no tool ran in that turn → a free **notice** to you ("treat it as unverified"), not a block, because answers often summarise work from earlier messages.

Each message is sent back at most once, never in a loop, and the answer is never stored or logged. On two weeks of the author's real use: 4 send-backs and 14 notices across 670 tasks. Two default standards back this up: every answer says what was verified and how, and what was not; and every scenario is tested, none skipped.

It never traps a session: after three requests it lets Claude finish and tells you what is still missing. Questions and explanations that change nothing get no plan, test design or review (an answer that claims a check passed is still compared with what ran). Expect the Opus review to add some token cost to every code change; that is the price of the safety net.

**Your standards ride along.** A short file, `~/.claude/model-profile/standards/standards.md`, is added to every new conversation (capped at 4,000 characters). The default rules: enterprise-grade quality, never claim "done" without driving the real flow, production is live so be backward-compatible and additive, testable SOLID design, fix only what was asked, and security by default. **Edit that file to your own rules.**

**Only your own work is reviewed (1.13.1).** The gate reads Git's reflog and counts only commits made during the task, what you left uncommitted and files Claude edited. Files that arrived by pull, merge, rebase, checkout, switch, reset or cherry-pick are not counted; a merge commit counts only for the files it resolved, and a conflict you fix during a rebase or cherry-pick is counted. When git history cannot tell (no reflog, expired entries, too many steps), everything is counted, as before. A finished background agent never starts a new task. A review round fixes only findings your change caused; a problem in another file is reported to you, never edited.
