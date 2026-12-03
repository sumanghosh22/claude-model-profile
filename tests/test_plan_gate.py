"""Opus plans the work, Opus designs the tests, Opus reviews the result.

The plan gate (PreToolUse on file edits) denies the first code edit of a task until an Opus plan
exists. The review gate (Stop) also asks for an Opus test design. Real git repositories and
real-format transcripts in a throwaway HOME.
"""

import fcntl
import json
import os
import subprocess
import threading
import time
import unittest
from pathlib import Path

from test_model_profile import EXIT_OK
from test_review_gate import MAX_BLOCKS, SESSION, ReviewGateTestCase

PRE_TOOL_USE = "PreToolUse"
DENY = "deny"
MAX_DENIALS = 3
PLAN_MARKER = "no code is edited before an Opus plan exists"
DESIGN_NEEDED = "No Opus test design was seen"
PARALLEL_TEST_LOCK_WAIT_SECONDS = 120


class PlanGateTestCase(ReviewGateTestCase):
    design_by_default = False

    def pre_tool(
        self,
        file_path: str | None = "app.py",
        tool: str = "Edit",
        **extra: object,
    ) -> dict | None:
        tool_input: object = {} if file_path is None else {"file_path": file_path}
        payload = self.payload(
            hook_event_name=PRE_TOOL_USE,
            tool_name=tool,
            tool_input=extra.pop("tool_input", tool_input),
            **extra,
        )
        result = self.hook("plan-gate", payload)
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def assert_denied(self, decision: dict | None) -> str:
        self.assertIsNotNone(decision)
        assert decision is not None
        output = decision["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], PRE_TOOL_USE)
        self.assertEqual(output["permissionDecision"], DENY)
        self.assertIn(PLAN_MARKER, output["permissionDecisionReason"])
        return output["permissionDecisionReason"]

    def assert_blocks_for_changes(self, decision: dict | None) -> str:
        self.assertIsNotNone(decision)
        assert decision is not None
        self.assertEqual(decision["decision"], "block")
        return decision["reason"]

    def attempt(self, message_id: str, edits: int = 1, path: str = "app.py") -> list:
        """One assistant message carrying `edits` edit calls; the hook runs once per call."""
        self.entries.append(
            {
                "type": "assistant",
                "message": {
                    "id": message_id,
                    "content": [
                        {
                            "type": "tool_use",
                            "id": f"{message_id}-{n}",
                            "name": "Edit",
                            "input": {
                                "file_path": path,
                                "old_string": "a",
                                "new_string": "b",
                            },
                        }
                        for n in range(edits)
                    ],
                },
            }
        )
        self.write_transcript()
        return [self.pre_tool(path) for _ in range(edits)]

    def record_exit_plan(self, approved: bool = True, call_id: str = "exit-1") -> None:
        self.entries.append(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": call_id,
                            "name": "ExitPlanMode",
                            "input": {"plan": "1. do it"},
                        }
                    ]
                },
            }
        )
        self.entries.append(
            self.tool_result(
                call_id, "approved" if approved else "rejected", not approved
            )
        )
        self.write_transcript()


class TestPlanGate(PlanGateTestCase):
    def test_the_first_code_edit_without_a_plan_is_denied(self) -> None:
        reason = self.assert_denied(self.pre_tool())
        self.assertIn("routing-planner", reason)

    def test_an_edit_after_the_plan_is_allowed(self) -> None:
        self.record_plan()
        self.assertIsNone(self.pre_tool())

    def test_a_plan_that_has_not_answered_yet_does_not_count(self) -> None:
        # an edit started in parallel with its own plan
        self.record_agent("routing-planner", "", "plan-1", answered=False)
        self.assert_denied(self.pre_tool())

    def test_a_failed_plan_does_not_count(self) -> None:
        self.record_agent("routing-planner", "agent crashed", "plan-1", is_error=True)
        self.assert_denied(self.pre_tool())

    def test_an_earlier_deep_reasoner_analysis_counts_as_the_plan(self) -> None:
        self.record_plan("deep-reasoner")
        self.assertIsNone(self.pre_tool())

    def test_an_approved_plan_from_plan_mode_counts(self) -> None:
        self.record_exit_plan(approved=True)
        self.assertIsNone(self.pre_tool())

    def test_a_rejected_plan_from_plan_mode_does_not_count(self) -> None:
        self.record_exit_plan(approved=False)
        self.assert_denied(self.pre_tool())

    def test_other_agents_are_not_a_plan(self) -> None:
        for agent in (
            "routing-test-designer",
            "code-reviewer",
            "Explore",
            "general-purpose",
        ):
            with self.subTest(agent=agent):
                self.new_prompt(f"task for {agent}")  # a fresh denial budget each time
                self.record_agent(agent, "done", f"call-{agent}")
                self.assert_denied(self.pre_tool())

    def test_a_plan_from_an_earlier_task_does_not_count(self) -> None:
        self.record_plan()
        self.assertIsNone(self.pre_tool())
        self.new_prompt("a different task")
        self.assert_denied(self.pre_tool())

    def test_docs_need_no_plan(self) -> None:
        for name in ("README.md", "notes.txt", "docs/guide.rst", "LICENSE"):
            with self.subTest(file=name):
                self.assertIsNone(self.pre_tool(name))

    def test_a_scratch_script_needs_no_plan(self) -> None:
        self.assertIsNone(self.pre_tool(str(self.scratch / "probe.py")))

    def test_scratch_inside_a_git_worktree_is_real_work(self) -> None:
        worktree = self.scratch / "wt"
        worktree.mkdir()
        subprocess.run(["git", "-C", str(worktree), "init", "-q"], check=True)
        self.assert_denied(self.pre_tool(str(worktree / "service.py")))

    def test_a_file_in_another_folder_needs_a_plan(self) -> None:
        other = self.home / "work" / "other"
        other.mkdir()
        self.assert_denied(self.pre_tool(str(other / "service.py")))

    def test_every_edit_tool_is_covered(self) -> None:
        for tool in ("Edit", "Write", "MultiEdit"):
            with self.subTest(tool=tool):
                self.new_prompt(f"task for {tool}")
                self.assert_denied(self.pre_tool("app.py", tool))
        self.new_prompt("notebook task")
        self.assert_denied(
            self.pre_tool(
                None, "NotebookEdit", tool_input={"notebook_path": "analysis.ipynb"}
            )
        )

    def test_other_tools_are_ignored(self) -> None:
        for tool in ("Read", "Bash", "Grep", "Agent", "Glob"):
            with self.subTest(tool=tool):
                self.assertIsNone(self.pre_tool("app.py", tool))

    def test_routing_off_means_no_gate(self) -> None:
        self.assertEqual(self.run_cli("off").returncode, EXIT_OK)
        self.assertIsNone(self.pre_tool())

    def test_it_never_blocks_on_a_malformed_request(self) -> None:
        self.assertIsNone(self.pre_tool(None))
        self.assertIsNone(self.pre_tool(None, tool_input="not a dict"))
        self.assertIsNone(self.pre_tool(None, tool_input={"file_path": ""}))
        self.assertIsNone(self.pre_tool(None, tool_input={"file_path": 42}))
        self.assertIsNone(self.pre_tool(None, tool_input=None))
        result = self.hook("plan-gate", "this is not json")
        self.assertEqual((result.returncode, result.stdout), (EXIT_OK, ""))
        result = self.hook("plan-gate", "[1, 2]")
        self.assertEqual((result.returncode, result.stdout), (EXIT_OK, ""))

    def test_without_a_usable_session_it_does_not_block(self) -> None:
        for session in (None, "", "../../escape", "x" * 300):
            with self.subTest(session=session):
                self.assertIsNone(self.pre_tool(session_id=session))

    def test_the_session_id_cannot_write_outside_the_review_folder(self) -> None:
        self.pre_tool(session_id="../../escape")
        self.assertFalse((self.claude_dir.parent / "escape.json").exists())
        self.assertFalse((self.claude_dir / "escape.json").exists())

    def test_once_planned_later_edits_skip_the_transcript(self) -> None:
        self.record_plan()
        self.assertIsNone(self.pre_tool())
        self.transcript.unlink()
        self.assertIsNone(self.pre_tool(), "remembered for this task")

    def test_the_decision_is_logged_without_file_names(self) -> None:
        self.pre_tool("secret-project/payroll.py")
        log = (self.claude_dir / "model-profile" / "sync.log").read_text()
        self.assertIn("plan_required", log)
        self.assertNotIn("payroll", log)


class TestTestDesignRequirement(PlanGateTestCase):
    def finish(self, designed: bool = True, reviewed: bool = True) -> None:
        (self.repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
        self.record_edit(str(self.repo / "app.py"))
        if designed:
            self.record_design()
        self.record_check()
        if reviewed:
            self.record_review("code-reviewer", "VERDICT: APPROVE")

    def test_finished_checked_and_reviewed_work_still_needs_a_test_design(self) -> None:
        self.finish(designed=False)
        reason = self.assert_blocks_for_changes(self.gate())
        self.assertIn(DESIGN_NEEDED, reason)
        self.assertNotIn("An Opus review is required", reason)
        self.assertNotIn("No passing test", reason)

    def test_with_the_design_it_is_allowed(self) -> None:
        self.finish()
        self.assertIsNone(self.gate())

    def test_a_design_that_has_not_answered_does_not_count(self) -> None:
        self.record_agent("routing-test-designer", "", "design-1", answered=False)
        self.finish(designed=False)
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_a_failed_design_does_not_count(self) -> None:
        self.record_agent("routing-test-designer", "crashed", "design-1", is_error=True)
        self.finish(designed=False)
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_the_plan_does_not_replace_the_test_design(self) -> None:
        self.record_plan()
        self.finish(designed=False)
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_the_design_does_not_replace_the_review(self) -> None:
        self.finish(reviewed=False)
        self.assert_blocks_for(self.gate(), "code-reviewer")

    def test_everything_missing_is_one_numbered_list_in_working_order(self) -> None:
        (self.repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
        reason = self.assert_blocks_for_changes(self.gate())
        design = reason.index("1. No Opus test design")
        check = reason.index("2. No passing test")
        review = reason.index("3. An Opus review is required")
        self.assertLess(design, check)
        self.assertLess(check, review)

    def test_a_change_to_tests_only_needs_no_design(self) -> None:
        test_file = self.repo / "tests" / "test_app.py"
        test_file.parent.mkdir()
        test_file.write_text("def test_it():\n    assert True\n", encoding="utf-8")
        self.record_edit(str(test_file))
        self.record_check()
        self.record_review("code-reviewer", "VERDICT: APPROVE")
        self.assertIsNone(self.gate())

    def test_docs_only_need_no_design(self) -> None:
        (self.repo / "README.md").write_text("# docs\n", encoding="utf-8")
        self.record_edit(str(self.repo / "README.md"))
        self.record_review("code-reviewer", "VERDICT: APPROVE")
        self.assertIsNone(self.gate())

    def test_tests_plus_code_need_the_design(self) -> None:
        test_file = self.repo / "tests" / "test_app.py"
        test_file.parent.mkdir()
        test_file.write_text("def test_it():\n    assert True\n", encoding="utf-8")
        self.record_edit(str(test_file))
        self.finish(designed=False)
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_a_design_from_an_earlier_task_does_not_count(self) -> None:
        self.record_design()
        self.new_prompt("next task")
        self.finish(designed=False)
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_after_three_requests_it_lets_claude_finish_and_says_what_is_missing(
        self,
    ) -> None:
        self.finish(designed=False)
        for _ in range(MAX_BLOCKS):
            self.assert_blocks_for_changes(self.gate())
        notice = self.gate()
        self.assertIsNotNone(notice)
        assert notice is not None
        self.assertNotIn("decision", notice)
        self.assertIn("no Opus test design was seen", notice["systemMessage"])

    def test_the_review_after_changes_required_is_unaffected(self) -> None:
        self.finish(reviewed=False)
        self.record_review("code-reviewer", "VERDICT: CHANGES REQUIRED", "review-1")
        reason = self.assert_blocks_for_changes(self.gate())
        self.assertIn("The last review requested changes", reason)
        self.assertNotIn("No Opus test design", reason)


class TestPlanGateBudget(PlanGateTestCase):
    GAVE_UP = "refused this task's edits 3 times"

    def test_edits_sent_together_are_one_attempt(self) -> None:
        for outcome in self.attempt("m1", edits=4):
            self.assert_denied(outcome)
        state = json.loads(
            (
                self.claude_dir / "model-profile" / "review" / f"{SESSION}.json"
            ).read_text()
        )
        self.assertEqual(state["plan_denied"], ["m1"])

    def test_the_model_always_gets_its_three_attempts(self) -> None:
        for number in range(MAX_DENIALS):
            for outcome in self.attempt(f"m{number}", edits=4):
                self.assert_denied(outcome)

    def test_after_three_refused_messages_work_continues_and_says_so_once(self) -> None:
        for number in range(MAX_DENIALS):
            self.assert_denied(self.attempt(f"m{number}")[0])
        first, second = self.attempt("m-last", edits=2)
        assert first is not None
        self.assertNotIn("hookSpecificOutput", first)
        self.assertIn(self.GAVE_UP, first["systemMessage"])
        self.assertIsNone(second, "said once")
        self.assertEqual(self.attempt("m-later"), [None])

    def test_the_budget_comes_back_with_each_task(self) -> None:
        for number in range(MAX_DENIALS):
            self.assert_denied(self.attempt(f"m{number}")[0])
        self.new_prompt("next task")
        self.assert_denied(self.attempt("n1")[0])

    def test_without_message_ids_each_call_counts(self) -> None:
        for _ in range(MAX_DENIALS):
            self.assert_denied(self.pre_tool())
        self.assertIn(self.GAVE_UP, self.pre_tool()["systemMessage"])

    def test_the_plan_arriving_between_attempts_ends_the_refusals(self) -> None:
        self.assert_denied(self.attempt("m1")[0])
        self.record_plan()
        self.assertEqual(self.attempt("m2"), [None])

    def test_a_missing_or_unreadable_transcript_never_blocks(self) -> None:
        self.transcript.unlink()
        self.assertIsNone(self.pre_tool())
        outside = self.home / "elsewhere.jsonl"
        outside.write_text("{}\n", encoding="utf-8")
        self.assertIsNone(self.pre_tool(transcript_path=str(outside)))
        self.assertIsNone(self.pre_tool(transcript_path=None))
        self.assertIsNone(self.pre_tool(transcript_path=42))

    def hold_lock(self, session: str, seconds: float) -> None:
        lock = self.claude_dir / "model-profile" / "review" / f"{session}.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        ready = threading.Event()

        def hold() -> None:
            with lock.open("a") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                ready.set()
                time.sleep(seconds)

        thread = threading.Thread(target=hold)
        thread.start()
        self.addCleanup(thread.join)
        ready.wait()

    def test_a_busy_lock_only_delays_the_decision(self) -> None:
        self.hold_lock(SESSION, 4)
        started = time.monotonic()
        self.assert_denied(self.pre_tool())
        self.assertLess(time.monotonic() - started, 4, "gives up waiting, then decides")

    def test_each_conversation_has_its_own_lock_file(self) -> None:
        self.pre_tool()
        self.pre_tool(session_id="another-chat")
        review = self.claude_dir / "model-profile" / "review"
        self.assertTrue((review / f"{SESSION}.lock").is_file())
        self.assertTrue((review / "another-chat.lock").is_file())

    def test_another_conversations_lock_changes_nothing(self) -> None:
        self.hold_lock("someone-elses-chat", 6)
        started = time.monotonic()
        self.assert_denied(self.pre_tool())
        self.assertLess(time.monotonic() - started, 2)

    def test_the_refusal_reason_tells_a_subagent_what_to_do(self) -> None:
        reason = self.assert_denied(self.pre_tool())
        self.assertIn("subagent", reason)


class TestWhatCountsAsDone(PlanGateTestCase):
    """Only finished, foreground work counts as a plan, a test design or a review."""

    def edit_app(self) -> None:
        (self.repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
        self.record_edit(str(self.repo / "app.py"))

    def test_a_background_planner_is_not_a_plan(self) -> None:
        self.record_agent("routing-planner", "launched", "p1", run_in_background=True)
        self.assert_denied(self.pre_tool())

    def test_a_background_test_designer_is_not_a_design(self) -> None:
        self.edit_app()
        self.record_agent(
            "routing-test-designer",
            "launched SCENARIOS: 1",
            "d1",
            run_in_background=True,
        )
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_a_design_without_its_closing_line_is_not_a_design(self) -> None:
        self.edit_app()
        self.record_agent("routing-test-designer", "S1 only a partial list", "d1")
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_a_background_reviewer_is_not_a_review(self) -> None:
        self.edit_app()
        self.record_design()
        self.record_check()
        self.record_agent(
            "code-reviewer", "launched VERDICT: APPROVE", "r1", run_in_background=True
        )
        self.assert_blocks_for(self.gate(), "code-reviewer")

    def test_a_review_without_a_verdict_is_not_an_approval(self) -> None:
        self.edit_app()
        self.record_design()
        self.record_check()
        self.record_agent("code-reviewer", "Looks fine to me.", "r1")
        reason = self.assert_blocks_for_changes(self.gate())
        self.assertIn("gave no verdict", reason)

    def test_a_review_that_failed_is_not_a_review(self) -> None:
        self.edit_app()
        self.record_design()
        self.record_check()
        self.record_agent("code-reviewer", "VERDICT: APPROVE", "r1", is_error=True)
        self.assert_blocks_for(self.gate(), "code-reviewer")

    def test_edits_after_an_approval_need_another_review(self) -> None:
        self.edit_app()
        self.record_design()
        self.record_check()
        self.record_review("code-reviewer", "VERDICT: APPROVE", "r1")
        self.assertIsNone(self.gate())
        test_file = self.repo / "tests" / "test_app.py"
        test_file.parent.mkdir()
        test_file.write_text("def test_it():\n    assert True\n", encoding="utf-8")
        self.record_edit(str(test_file))
        self.record_check()
        reason = self.assert_blocks_for_changes(self.gate())
        self.assertIn("you edited after it", reason)
        self.assertIn("code-reviewer agent again", reason)
        self.record_review("code-reviewer", "VERDICT: APPROVE", "r2")
        self.assertIsNone(self.gate())

    def test_a_refused_edit_changes_nothing(self) -> None:
        other = self.home / "work" / "other"
        other.mkdir()
        (other / "x.py").write_text("x = 1\n", encoding="utf-8")
        self.record_failed_edit(str(other / "x.py"))
        self.assertIsNone(self.gate())

    def test_a_refused_edit_does_not_undo_a_passing_check(self) -> None:
        self.edit_app()
        self.record_design()
        self.record_check()
        self.record_review("code-reviewer", "VERDICT: APPROVE", "r1")
        other = self.home / "work" / "other"
        other.mkdir()
        self.record_failed_edit(str(other / "later.py"))
        self.assertIsNone(self.gate())

    def test_odd_tool_calls_in_the_transcript_do_not_switch_the_gate_off(self) -> None:
        self.entries.append(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "odd-1",
                            "name": "Agent",
                            "input": {"subagent_type": ["routing-planner"]},
                        },
                        {
                            "type": "tool_use",
                            "id": "odd-2",
                            "name": "Edit",
                            "input": {"file_path": "/work/a\x00b.py"},
                        },
                    ]
                },
            }
        )
        self.edit_app()
        self.assert_blocks_for_changes(self.gate())


class TestWhatIsProjectWork(PlanGateTestCase):
    def test_memory_notes_and_plan_files_are_not_reviewed(self) -> None:
        for relative in (
            "projects/-a-b/memory/note.md",
            "plans/plan.md",
            "todos/t.json",
        ):
            with self.subTest(file=relative):
                path = self.claude_dir / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x\n", encoding="utf-8")
                self.new_prompt("write a note")
                self.record_edit(str(path))
                self.assertIsNone(self.gate())

    def test_a_hook_script_under_the_claude_folder_is_real_code(self) -> None:
        script = self.claude_dir / "hooks" / "check.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("print('x')\n", encoding="utf-8")
        self.record_edit(str(script))
        self.assert_blocks_for_changes(self.gate())

    def test_one_file_under_two_spellings_is_listed_once(self) -> None:
        other = self.home / "work" / "other"
        other.mkdir()
        (other / "x.py").write_text("x = 1\n", encoding="utf-8")
        self.record_edit(str(other / "x.py"))
        self.record_edit(str(other / "sub" / ".." / "x.py"))
        self.record_edit(str(other / "." / "x.py"))
        self.assertIn("1 file(s)", self.assert_blocks_for_changes(self.gate()))

    def test_a_named_pipe_does_not_hold_the_hook(self) -> None:
        other = self.home / "work" / "other"
        other.mkdir()
        pipe = other / "pipe.py"
        os.mkfifo(pipe)
        self.record_edit(str(pipe))
        started = time.monotonic()
        reason = self.assert_blocks_for_changes(self.gate())
        self.assertLess(time.monotonic() - started, 10)
        self.assertIn("pipe.py", reason)

    def test_old_secrets_in_another_repo_are_not_blamed_on_the_task(self) -> None:
        other = self.home / "work" / "other-repo"
        other.mkdir()
        git = ["git", "-C", str(other)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "config", "user.email", "t@example.com"], check=True)
        subprocess.run([*git, "config", "user.name", "T"], check=True)
        (other / "old.py").write_text(
            "KEY = 'AKIAABCDEFGHIJKLMNOP'\nv = 1\n", encoding="utf-8"
        )
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "old"], check=True)
        self.new_prompt("edit it")
        (other / "old.py").write_text(
            "KEY = 'AKIAABCDEFGHIJKLMNOP'\nv = 2\n", encoding="utf-8"
        )
        self.record_edit(str(other / "old.py"))
        self.assertNotIn("AWS access key", self.assert_blocks_for_changes(self.gate()))

    def test_a_new_file_in_another_repo_is_scanned_whole(self) -> None:
        other = self.home / "work" / "other-repo"
        other.mkdir()
        subprocess.run(["git", "-C", str(other), "init", "-q"], check=True)
        (other / "new.py").write_text(
            "KEY = 'AKIAABCDEFGHIJKLMNOP'\n", encoding="utf-8"
        )
        self.record_edit(str(other / "new.py"))
        self.assertIn("AWS access key", self.assert_blocks_for_changes(self.gate()))

    def test_parent_folder_names_do_not_pick_the_reviewer(self) -> None:
        service = self.home / "work" / "auth-service"
        service.mkdir()
        subprocess.run(["git", "-C", str(service), "init", "-q"], check=True)
        (service / "main.py").write_text("x = 1\n", encoding="utf-8")
        self.record_edit(str(service / "main.py"))
        self.assert_blocks_for(self.gate(), "code-reviewer")

    def test_a_project_inside_a_folder_named_tests_still_needs_a_design(self) -> None:
        project = self.home / "work" / "tests" / "proj"
        project.mkdir(parents=True)
        subprocess.run(["git", "-C", str(project), "init", "-q"], check=True)
        (project / "app.py").write_text("x = 1\n", encoding="utf-8")
        self.record_edit(str(project / "app.py"))
        self.assertIn(DESIGN_NEEDED, self.assert_blocks_for_changes(self.gate()))

    def test_requirements_and_build_files_are_not_documents(self) -> None:
        for name in ("requirements.txt", "requirements-dev.txt", "CMakeLists.txt"):
            with self.subTest(file=name):
                self.new_prompt(f"edit {name}")
                self.assert_denied(self.pre_tool(name))
        self.new_prompt("edit notes")
        self.assertIsNone(self.pre_tool("notes.txt"))


class TestApprovalSurvivesThrowawayEdits(PlanGateTestCase):
    def approved_work(self) -> None:
        (self.repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
        self.record_edit(str(self.repo / "app.py"))
        self.record_design()
        self.record_check()
        self.record_review("code-reviewer", "VERDICT: APPROVE", "r1")
        self.assertIsNone(self.gate())

    def test_a_memory_note_after_the_approval_changes_nothing(self) -> None:
        self.approved_work()
        note = self.claude_dir / "projects" / "-a" / "memory" / "x.md"
        note.parent.mkdir(parents=True)
        note.write_text("x\n", encoding="utf-8")
        self.record_edit(str(note))
        self.assertIsNone(self.gate())

    def test_a_scratch_script_after_the_approval_changes_nothing(self) -> None:
        self.approved_work()
        script = self.scratch / "probe.py"
        script.write_text("print(1)\n", encoding="utf-8")
        self.record_edit(str(script))
        self.assertIsNone(self.gate())

    def test_a_real_edit_after_the_approval_still_needs_a_review(self) -> None:
        self.approved_work()
        (self.repo / "other.py").write_text("x = 1\n", encoding="utf-8")
        self.record_edit(str(self.repo / "other.py"))
        self.assertIn(
            "you edited after it", self.assert_blocks_for_changes(self.gate())
        )


class TestVerdictsAndMarkers(PlanGateTestCase):
    def edit_and_check(self) -> None:
        (self.repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
        self.record_edit(str(self.repo / "app.py"))
        self.record_design()
        self.record_check()

    def test_the_last_verdict_line_wins_over_one_it_quotes(self) -> None:
        self.edit_and_check()
        self.record_agent(
            "code-reviewer",
            "The earlier VERDICT: CHANGES REQUIRED items are fixed.\nVERDICT: APPROVE",
            "r1",
        )
        self.assertIsNone(self.gate())

    def test_an_approval_that_is_quoted_before_a_rejection_is_a_rejection(self) -> None:
        self.edit_and_check()
        self.record_agent(
            "code-reviewer",
            "Not VERDICT: APPROVE yet.\nVERDICT: CHANGES REQUIRED",
            "r1",
        )
        self.assertIn("gave no verdict", self.assert_blocks_for_changes(self.gate()))

    def test_the_verdict_is_read_without_regard_to_case(self) -> None:
        self.edit_and_check()
        self.record_agent("code-reviewer", "verdict: approve", "r1")
        self.assertIsNone(self.gate())

    def test_the_design_marker_is_read_without_regard_to_case(self) -> None:
        (self.repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
        self.record_edit(str(self.repo / "app.py"))
        self.record_agent("routing-test-designer", "S1 ...\nscenarios: 3", "d1")
        self.record_check()
        self.record_review("code-reviewer", "VERDICT: APPROVE")
        self.assertIsNone(self.gate())

    def test_the_gate_asks_the_reviewer_for_a_verdict_line(self) -> None:
        (self.repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
        self.record_edit(str(self.repo / "app.py"))
        reason = self.assert_blocks_for(self.gate(), "code-reviewer")
        self.assertIn("`VERDICT: APPROVE` or `VERDICT: CHANGES REQUIRED`", reason)
        self.assertIn("scenario table", reason)


class TestWhatIsADocument(PlanGateTestCase):
    NOT_DOCS = (
        "dev-requirements.txt",
        "test-requirements.txt",
        "requirements/base.txt",
        "requirements/prod.txt",
        "docs/requirements.txt",
        "REQUIREMENTS.TXT",
        "a/b/CMakeLists.txt",
        "notice_service.py",
        "authors.py",
        "license_check.py",
        "changelog_parser.py",
        "constraints.txt",
    )
    DOCS = (
        "notes.txt",
        "README.md",
        "NOTICE",
        "LICENSE",
        "LICENSE.md",
        "CHANGELOG.md",
        "AUTHORS",
        "docs/guide.rst",
        "logo.png",
    )

    def test_build_inputs_and_code_that_looks_like_documents_need_a_plan(self) -> None:
        for name in self.NOT_DOCS:
            with self.subTest(file=name):
                self.new_prompt(f"edit {name}")
                self.assert_denied(self.pre_tool(name))

    def test_real_documents_need_no_plan(self) -> None:
        for name in self.DOCS:
            with self.subTest(file=name):
                self.assertIsNone(self.pre_tool(name))


class TestLinesOfFilesElsewhere(PlanGateTestCase):
    def other_repo(self) -> Path:
        other = self.home / "work" / "other-repo"
        other.mkdir()
        git = ["git", "-C", str(other)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "config", "user.email", "t@example.com"], check=True)
        subprocess.run([*git, "config", "user.name", "T"], check=True)
        return other

    def test_a_one_line_edit_to_a_long_tracked_file_is_not_a_big_change(self) -> None:
        other = self.other_repo()
        long_text = "".join(f"x{i} = {i}\n" for i in range(200))
        (other / "big.py").write_text(long_text, encoding="utf-8")
        subprocess.run(["git", "-C", str(other), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", "x"], check=True)
        self.new_prompt("edit one line")
        (other / "big.py").write_text(
            long_text.replace("x5 = 5", "x5 = 6"), encoding="utf-8"
        )
        self.record_edit(str(other / "big.py"))
        self.assert_blocks_for(self.gate(), "code-reviewer")

    def test_a_large_new_file_elsewhere_is_a_big_change(self) -> None:
        other = self.other_repo()
        (other / "big.py").write_text(
            "".join(f"x{i} = {i}\n" for i in range(200)), encoding="utf-8"
        )
        self.record_edit(str(other / "big.py"))
        self.assert_blocks_for(self.gate(), "deep-reasoner")

    def test_without_a_snapshot_a_large_file_is_still_a_big_change(self) -> None:
        plain = self.home / "notes"
        plain.mkdir()
        big = self.home / "work" / "big.py"
        big.parent.mkdir(exist_ok=True)
        big.write_text("".join(f"x{i} = {i}\n" for i in range(200)), encoding="utf-8")
        self.entries.append({"type": "user", "message": {"content": "edit"}})
        self.write_transcript()
        self.record_edit(str(big))
        result = self.hook("review-gate", self.payload(cwd=str(plain)))
        self.assertIn("deep-reasoner", json.loads(result.stdout)["reason"])


class TestDiffHeaders(PlanGateTestCase):
    SECRET = "KEY = 'AKIAABCDEFGHIJKLMNOP'\n"

    def commit_then_change(
        self, name: str, config: tuple[str, str] | None = None
    ) -> None:
        git = ["git", "-C", str(self.repo)]
        if config:
            subprocess.run([*git, "config", *config], check=True)
        (self.repo / name).write_text(self.SECRET + "v = 1\n", encoding="utf-8")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "old"], check=True)
        self.new_prompt("edit it")
        (self.repo / name).write_text(self.SECRET + "v = 2\n", encoding="utf-8")
        self.record_edit(str(self.repo / name))

    def test_a_file_name_with_a_space_keeps_its_old_secret_out_of_the_findings(
        self,
    ) -> None:
        self.commit_then_change("my file.py")
        self.assertNotIn("AWS access key", self.assert_blocks_for_changes(self.gate()))

    def test_a_new_secret_in_a_file_with_a_space_is_named_without_stray_characters(
        self,
    ) -> None:
        self.commit_then_change("my file.py")
        (self.repo / "my file.py").write_text(
            self.SECRET + "OTHER = 'AKIAQRSTUVWXYZ234567'\n", encoding="utf-8"
        )
        reason = self.assert_blocks_for_changes(self.gate())
        self.assertIn("`my file.py:2` (AWS access key)", reason)

    def test_a_repository_that_prints_other_diff_prefixes_is_read_the_same(
        self,
    ) -> None:
        self.commit_then_change("plain.py", ("diff.mnemonicPrefix", "true"))
        self.assertNotIn("AWS access key", self.assert_blocks_for_changes(self.gate()))

    def test_a_repository_with_no_prefix_is_read_the_same(self) -> None:
        self.commit_then_change("plain.py", ("diff.noprefix", "true"))
        self.assertNotIn("AWS access key", self.assert_blocks_for_changes(self.gate()))

    def test_a_new_secret_on_an_added_line_is_still_found(self) -> None:
        self.commit_then_change("plain.py")
        (self.repo / "plain.py").write_text(
            self.SECRET + "OTHER = 'AKIAQRSTUVWXYZ234567'\n", encoding="utf-8"
        )
        self.assertIn("AWS access key", self.assert_blocks_for_changes(self.gate()))

    def test_glob_characters_in_a_file_name_do_not_pull_in_other_files(self) -> None:
        other = self.home / "work" / "other-repo"
        other.mkdir()
        git = ["git", "-C", str(other)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "config", "user.email", "t@example.com"], check=True)
        subprocess.run([*git, "config", "user.name", "T"], check=True)
        (other / "a.py").write_text("x = 1\n", encoding="utf-8")
        (other / "[ab].py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
        self.new_prompt("edit it")
        # only the oddly named file is edited; its neighbour gains a secret on an added line
        (other / "a.py").write_text("x = 1\n" + self.SECRET, encoding="utf-8")
        (other / "[ab].py").write_text("x = 2\n", encoding="utf-8")
        self.record_edit(str(other / "[ab].py"))
        self.assertNotIn("AWS access key", self.assert_blocks_for_changes(self.gate()))


class TestStateWrites(PlanGateTestCase):
    def test_parallel_updates_of_one_conversation_all_survive(self) -> None:
        from loader import load_script
        from paths import PROFILE_CLI

        tool = load_script(PROFILE_CLI, self.home, "model_profile_state")
        # The shipped 1 s wait is a deliberate fail-open for hooks. 24 simultaneous writers on a
        # slow CI runner can outlast it, so this test gives the lock enough time to prove the
        # locking itself; the busy-lock fallback has its own test.
        tool.HOOK_STATE_LOCK_WAIT_SECONDS = PARALLEL_TEST_LOCK_WAIT_SECONDS
        state_path = self.claude_dir / "model-profile" / "review" / "parallel.json"
        keys = [f"key{n}" for n in range(24)]
        threads = [
            threading.Thread(
                target=tool.merge_session_state,
                args=(state_path, lambda _, k=k: {k: True}),
            )
            for k in keys
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(set(json.loads(state_path.read_text())), set(keys))

    def test_old_lock_files_are_tidied_with_the_state_files(self) -> None:
        review = self.claude_dir / "model-profile" / "review"
        stale = review / "old-chat.lock"
        stale.write_text("", encoding="utf-8")
        long_ago = time.time() - 30 * 86400
        os.utime(stale, (long_ago, long_ago))
        self.new_prompt("a new task")  # the snapshot prunes
        self.assertFalse(stale.exists())


USER_PRE_TOOL_HOOK = {
    "matcher": "Bash",
    "hooks": [{"type": "command", "command": "bash my-own-check.sh"}],
}


class TestHookRegistration(PlanGateTestCase):
    def settings_hooks(self) -> dict:
        return json.loads(Path(self.settings_path).read_text())["hooks"]

    def test_on_registers_the_plan_gate_for_file_edits_only(self) -> None:
        groups = self.settings_hooks()["PreToolUse"]
        ours = [g for g in groups if "plan-gate" in json.dumps(g)]
        self.assertEqual(len(ours), 1)
        self.assertEqual(ours[0]["matcher"], "Edit|Write|MultiEdit|NotebookEdit")

    def test_your_own_pretooluse_hooks_survive_on_and_off(self) -> None:
        self.run_cli("off")
        settings = json.loads(self.settings_path.read_text())
        settings["hooks"] = {"PreToolUse": [USER_PRE_TOOL_HOOK]}
        self.settings_path.write_text(json.dumps(settings))
        self.run_cli("on")
        groups = self.settings_hooks()["PreToolUse"]
        self.assertIn(USER_PRE_TOOL_HOOK, groups)
        self.assertEqual(sum("plan-gate" in json.dumps(g) for g in groups), 1)
        self.run_cli("off")
        self.assertEqual(self.settings_hooks()["PreToolUse"], [USER_PRE_TOOL_HOOK])

    def test_repair_does_not_duplicate_it(self) -> None:
        self.run_cli("repair")
        self.run_cli("repair")
        groups = self.settings_hooks()["PreToolUse"]
        self.assertEqual(sum("plan-gate" in json.dumps(g) for g in groups), 1)

    def test_status_reports_the_hooks_as_active(self) -> None:
        self.assertIn("review gate: active", self.run_cli("status").stdout)

    def plan_gate_groups(self) -> list[dict]:
        groups = self.settings_hooks().get("PreToolUse", [])
        return [g for g in groups if "plan-gate" in json.dumps(g)]

    def test_a_missing_plan_gate_is_reported_by_status(self) -> None:
        settings = json.loads(self.settings_path.read_text())
        del settings["hooks"]["PreToolUse"]
        self.settings_path.write_text(json.dumps(settings))
        self.assertIn("review gate: inactive", self.run_cli("status").stdout)

    def test_repair_puts_a_missing_plan_gate_back_with_its_matcher(self) -> None:
        settings = json.loads(self.settings_path.read_text())
        del settings["hooks"]["PreToolUse"]  # settings as 1.12 left them
        self.settings_path.write_text(json.dumps(settings))
        self.assertEqual(self.run_cli("repair").returncode, EXIT_OK)
        groups = self.plan_gate_groups()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["matcher"], "Edit|Write|MultiEdit|NotebookEdit")
        self.assertIn("review gate: active", self.run_cli("status").stdout)

    def test_a_plan_gate_in_a_group_for_other_tools_never_fires_and_is_noticed(
        self,
    ) -> None:
        settings = json.loads(self.settings_path.read_text())
        for group in settings["hooks"]["PreToolUse"]:
            if "plan-gate" in json.dumps(group):
                group["matcher"] = "Bash"
        self.settings_path.write_text(json.dumps(settings))
        self.assertIn("review gate: inactive", self.run_cli("status").stdout)

    def test_repair_moves_it_to_a_group_that_fires_and_keeps_your_other_entries(
        self,
    ) -> None:
        settings = json.loads(self.settings_path.read_text())
        ours = next(
            g for g in settings["hooks"]["PreToolUse"] if "plan-gate" in json.dumps(g)
        )
        ours["matcher"] = "Bash"
        ours["hooks"].append({"type": "command", "command": "echo mine"})
        self.settings_path.write_text(json.dumps(settings))
        self.run_cli("repair")
        self.assertEqual(
            [g["matcher"] for g in self.plan_gate_groups()],
            ["Edit|Write|MultiEdit|NotebookEdit"],
        )
        wrong = [
            g for g in self.settings_hooks()["PreToolUse"] if g.get("matcher") == "Bash"
        ]
        self.assertEqual(
            [h["command"] for g in wrong for h in g["hooks"]], ["echo mine"]
        )

    def test_odd_entries_next_to_our_hook_do_not_crash_repair(self) -> None:
        settings = json.loads(self.settings_path.read_text())
        ours = next(
            g for g in settings["hooks"]["PreToolUse"] if "plan-gate" in json.dumps(g)
        )
        ours["matcher"] = "Bash"
        ours["hooks"].insert(0, "not a dict")
        self.settings_path.write_text(json.dumps(settings))
        result = self.run_cli("repair")
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_the_agents_are_installed_with_routing(self) -> None:
        names = self.installed_agent_names()
        self.assertIn("routing-planner.md", names)
        self.assertIn("routing-test-designer.md", names)


if __name__ == "__main__":
    unittest.main()
