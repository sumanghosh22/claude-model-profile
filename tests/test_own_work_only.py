"""The review gate looks at the task's own work only, never at history that arrived by git.

A `git pull` made the Stop gate demand an Opus review of every incoming file. These tests use
real git repositories (a bare remote and a teammate's clone) and real-format transcripts in a
throwaway HOME. Each test carries the ID of the scenario the Opus test designer listed for it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from loader import load_script
from paths import PROFILE_CLI
from test_review_gate import SESSION, ReviewGateTestCase

LISTED_FILES = re.compile(r"this task changed \d+ file\(s\): (.*?)\. Before you finish")
BACKTICKED = re.compile(r"`([^`]+)`")
SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40
INCOMING_FILE_COUNT = 40
HUGE_PULL_FILES = 2100
LONG_REFLOG_LINES = 10_000
GATE_SECONDS_LIMIT = 5.0
UNIT_SEPARATOR = "\x1f"


def reflog_output(entries: list[tuple[str, str]]) -> str:
    """`git log -g -z --format=%H<US>%gs` output, newest first."""
    return "".join(f"{sha}{UNIT_SEPARATOR}{subject}\0" for sha, subject in entries)


class OwnWorkTestCase(ReviewGateTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.tool = load_script(PROFILE_CLI, self.home, "model_profile_own_work")
        self.git("config", "pull.rebase", "false")
        self.git("config", "commit.gpgsign", "false")
        self.remote = self.home / "remote.git"
        branch = self.branch_of(self.repo)
        subprocess.run(
            [
                "git",
                "init",
                "--bare",
                "-q",
                f"--initial-branch={branch}",
                str(self.remote),
            ],
            check=True,
        )
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-q", "-u", "origin", "HEAD")
        self.mate = self.home / "mate"
        subprocess.run(
            ["git", "clone", "-q", str(self.remote), str(self.mate)], check=True
        )
        self.mate_git("config", "user.email", "mate@example.com")
        self.mate_git("config", "user.name", "Mate")
        self.mate_git("config", "commit.gpgsign", "false")

    # -- git helpers ---------------------------------------------------------------------
    def run_in(self, directory: Path, *args: str, env: dict | None = None) -> str:
        return subprocess.run(
            ["git", "-C", str(directory), *args],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, **(env or {})},
        ).stdout

    def mate_git(self, *args: str) -> str:
        return self.run_in(self.mate, *args)

    def branch_of(self, repo: Path) -> str:
        return self.run_in(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()

    def mate_push(self, files: dict[str, str], message: str = "upstream") -> None:
        for name, content in files.items():
            path = self.mate / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.mate_git("add", "-A")
        self.mate_git("commit", "-q", "-m", message)
        self.mate_git("push", "-q", "origin", "HEAD")

    def pull(self, *args: str) -> None:
        self.git("pull", "-q", "--no-edit", *args)

    def write_file(self, name: str, content: str = "x = 1\n") -> Path:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def commit_file(
        self, name: str, content: str = "x = 1\n", edited: bool = False
    ) -> None:
        self.write_file(name, content)
        if edited:
            self.record_edit(str(self.repo / name))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"own {name}")

    def snapshot(self) -> None:
        self.new_prompt("the task")

    def use_repo(self, path: Path, *init_args: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", *init_args, str(path)], check=True)
        self.repo = path
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")
        self.git("config", "commit.gpgsign", "false")

    # -- observers -----------------------------------------------------------------------
    def listed(self) -> set[str]:
        """The files the Stop gate names as this task's work; empty when it lets the task go."""
        decision = self.gate()
        if decision is None:
            return set()
        match = LISTED_FILES.search(decision.get("reason", ""))
        self.assertIsNotNone(match, decision)
        assert match is not None
        return set(BACKTICKED.findall(match.group(1)))

    def saved_state(self) -> dict:
        path = self.claude_dir / "model-profile" / "review" / f"{SESSION}.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def log_text(self) -> str:
        path = self.claude_dir / "model-profile" / "sync.log"
        return path.read_text() if path.exists() else ""

    def fingerprint(self, head: str, files: dict[str, str] | None = None):
        return self.tool.TreeFingerprint(str(self.repo), head, files or {})

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").strip()

    def reflog_subjects(self) -> list[str]:
        return self.git("log", "-g", "--format=%gs", "HEAD").splitlines()


# ---------------------------------------------------------------------------------------
class TestHistoryThatArrivedIsNotTheTasksWork(OwnWorkTestCase):
    def test_a_fast_forward_pull_alone_is_never_reviewed(self) -> None:
        """T01"""
        self.mate_push({f"in{i}.txt": "x\n" for i in range(INCOMING_FILE_COUNT)})
        self.pull()
        self.assertEqual(self.listed(), set())

    def test_a_pull_that_makes_a_merge_commit_is_not_reviewed(self) -> None:
        """T02"""
        self.commit_file("local.py")
        self.snapshot()
        self.mate_push({"remote.py": "y = 1\n"})
        self.pull()
        self.assertEqual(self.listed(), set())

    def test_own_commit_then_pull_counts_only_own_files(self) -> None:
        """T03"""
        self.commit_file("a.py")
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.assertEqual(self.listed(), {"a.py"})

    def test_pull_then_own_commit_counts_only_own_files(self) -> None:
        """T04"""
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.commit_file("a.py")
        self.assertEqual(self.listed(), {"a.py"})

    def test_editing_an_incoming_file_left_dirty_is_reviewed(self) -> None:
        """T05"""
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.write_file("b.py", "y = 2\n")
        self.record_edit(str(self.repo / "b.py"))
        self.assertEqual(self.listed(), {"b.py"})

    def test_editing_an_incoming_file_and_committing_is_reviewed(self) -> None:
        """T06"""
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.commit_file("b.py", "y = 2\n", edited=True)
        self.assertEqual(self.listed(), {"b.py"})

    def test_an_edit_undone_after_a_pull_is_not_reviewed(self) -> None:
        """T07"""
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.write_file("b.py", "y = 2\n")
        self.record_edit(str(self.repo / "b.py"))
        self.write_file("b.py", "y = 1\n")
        self.record_edit(str(self.repo / "b.py"))
        self.assertEqual(self.listed(), set())

    def test_a_huge_pull_is_not_reviewed(self) -> None:
        """T62"""
        self.mate_push({f"bulk/f{i}.txt": "x\n" for i in range(HUGE_PULL_FILES)})
        self.pull()
        self.assertEqual(self.listed(), set())

    def test_incoming_only_spends_no_review_block(self) -> None:
        """T65"""
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.assertEqual(self.listed(), set())
        self.assertEqual(self.saved_state().get("blocks", 0), 0)

    def test_interleaved_pulls_and_commits(self) -> None:
        """T69"""
        self.mate_push({"b1.py": "1\n"})
        self.pull()
        self.commit_file("own1.py")
        self.mate_push({"b2.py": "2\n"})
        self.pull()
        self.commit_file("own2.py")
        self.assertEqual(self.listed(), {"own1.py", "own2.py"})

    def test_file_touched_by_own_and_incoming_counts(self) -> None:
        """T71"""
        base = "line1\nline2\nline3\nline4\nline5\nline6\nline7\n"
        self.commit_file("i.py", base)
        self.git("push", "-q", "origin", "HEAD")
        self.mate_git("pull", "-q")
        self.snapshot()
        self.commit_file("i.py", base.replace("line1", "own1"))
        self.mate_push({"i.py": base.replace("line7", "theirs7")})
        self.pull()
        self.assertEqual(self.listed(), {"i.py"})

    def test_no_path_and_no_commit_subject_reaches_the_log(self) -> None:
        """T64"""
        self.mate_push({"CANARY_FILE_IN.py": "1\n"}, message="CANARY_SUBJECT_IN")
        self.pull()
        self.commit_file("CANARY_FILE_OWN.py")
        self.git("commit", "-q", "--amend", "-m", "CANARY_SUBJECT_OWN")
        self.listed()
        log = self.log_text()
        for canary in ("CANARY_FILE", "CANARY_SUBJECT"):
            self.assertNotIn(canary, log)


# ---------------------------------------------------------------------------------------
class TestMergesAndConflicts(OwnWorkTestCase):
    def conflicting_branches(self) -> None:
        """c.py differs on both sides; the other side also adds d.py. Not yet merged."""
        self.commit_file("c.py", "base\n")
        base = self.head()
        self.git("checkout", "-q", "-b", "other")
        self.write_file("c.py", "other\n")
        self.write_file("d.py", "d\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "other side")
        self.git("checkout", "-q", "-")
        self.assertEqual(base, self.head())
        self.commit_file("c.py", "main\n")
        self.snapshot()

    def merge_with_conflict(self) -> None:
        result = subprocess.run(
            ["git", "-C", str(self.repo), "merge", "other"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0, "the merge must conflict")

    def finish_merge(self) -> None:
        self.git("add", "-A")
        self.run_in(self.repo, "commit", "-q", "--no-edit")

    def test_merge_conflict_fixed_by_edit_counts_only_the_conflict_file(self) -> None:
        """T08"""
        self.conflicting_branches()
        self.merge_with_conflict()
        self.write_file("c.py", "resolved\n")
        self.record_edit(str(self.repo / "c.py"))
        self.finish_merge()
        self.assertEqual(self.listed(), {"c.py"})

    def test_merge_conflict_fixed_by_bash_counts_via_combined_diff(self) -> None:
        """T09"""
        self.conflicting_branches()
        self.merge_with_conflict()
        self.write_file("c.py", "resolved by a script\n")
        self.finish_merge()
        self.assertEqual(self.listed(), {"c.py"})

    def test_conflict_resolved_to_one_side_is_not_counted(self) -> None:
        """T10: the result equals a parent, so the combined diff leaves the file out."""
        self.conflicting_branches()
        self.merge_with_conflict()
        self.git("checkout", "--ours", "c.py")
        self.finish_merge()
        self.assertEqual(self.listed(), set())

    def test_a_clean_merge_of_another_branch_is_not_reviewed(self) -> None:
        """T11: both sides changed c.py in different places and git merged it by itself."""
        base = "".join(f"line{i}\n" for i in range(1, 21))
        self.commit_file("c.py", base)
        self.git("checkout", "-q", "-b", "other")
        self.commit_file("c.py", base.replace("line2\n", "other2\n"))
        self.git("checkout", "-q", "-")
        self.commit_file("c.py", base.replace("line19\n", "main19\n"))
        self.snapshot()
        self.git("merge", "-q", "--no-edit", "other")
        self.assertEqual(self.listed(), set())

    def test_a_merge_of_an_incoming_branch_is_not_reviewed(self) -> None:
        """T26"""
        self.git("checkout", "-q", "-b", "other")
        self.commit_file("o.py")
        self.git("checkout", "-q", "-")
        self.snapshot()
        self.git("merge", "-q", "--no-edit", "other")
        self.assertEqual(self.listed(), set())


# ---------------------------------------------------------------------------------------
class TestRebaseAmendAndCherryPick(OwnWorkTestCase):
    def interactive_rebase(self, count: int, verb: str) -> None:
        editor = self.scratch / "todo_editor.py"
        editor.write_text(
            "import sys\n"
            "p = sys.argv[1]\n"
            "lines = open(p).read().splitlines()\n"
            "picks = [i for i, l in enumerate(lines) if l.startswith('pick ')]\n"
            f"for i in picks[1:]:\n    lines[i] = lines[i].replace('pick', '{verb}', 1)\n"
            "open(p, 'w').write('\\n'.join(lines) + '\\n')\n",
            encoding="utf-8",
        )
        self.run_in(
            self.repo,
            "rebase",
            "-q",
            "-i",
            f"HEAD~{count}",
            env={
                "GIT_SEQUENCE_EDITOR": f"{sys.executable} {editor}",
                "GIT_EDITOR": "true",
            },
        )

    def test_pull_rebase_over_own_commits_counts_own_files_only(self) -> None:
        """T12"""
        self.commit_file("a.py")
        self.commit_file("e.py")
        self.mate_push({"b.py": "y = 1\n"})
        self.git("pull", "-q", "--rebase")
        self.assertEqual(self.listed(), {"a.py", "e.py"})

    def test_squashing_own_commits_keeps_them_counted(self) -> None:
        """T13"""
        self.commit_file("a.py")
        self.commit_file("e.py")
        self.interactive_rebase(2, "squash")
        self.assertEqual(self.listed(), {"a.py", "e.py"})

    def test_rewriting_pre_task_commits_is_not_reviewed(self) -> None:
        """T14"""
        self.commit_file("old1.py")
        self.commit_file("old2.py")
        self.snapshot()
        self.interactive_rebase(2, "squash")
        self.assertEqual(self.listed(), set())

    def test_amending_a_pre_task_commit_counts_only_the_amended_change(self) -> None:
        """T15"""
        self.commit_file("old.py")
        self.snapshot()
        self.write_file("x.py")
        self.git("add", "-A")
        self.git("commit", "-q", "--amend", "--no-edit")
        self.assertEqual(self.listed(), {"x.py"})

    def rebase_onto_conflicting_main(self) -> None:
        """A pre-task feature commit and a main commit both change f.py; main also adds g.py."""
        main_branch = self.branch_of(self.repo)
        self.commit_file("f.py", "base\n")
        self.git("checkout", "-q", "-b", "feature")
        self.commit_file("f.py", "feature\n")
        self.git("checkout", "-q", main_branch)
        self.write_file("f.py", "main\n")
        self.write_file("g.py", "g\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "main side")
        self.git("checkout", "-q", "feature")
        self.snapshot()
        result = subprocess.run(
            ["git", "-C", str(self.repo), "rebase", main_branch],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0, "the rebase must stop on a conflict")

    def test_rebase_conflict_fixed_by_edit_is_reviewed(self) -> None:
        """R-A (review major 2): the file the task resolved counts, the incoming one does not."""
        self.rebase_onto_conflicting_main()
        self.write_file("f.py", "resolved\n")
        self.record_edit(str(self.repo / "f.py"))
        self.git("add", "-A")
        self.run_in(self.repo, "-c", "core.editor=true", "rebase", "--continue")
        self.assertEqual(self.listed(), {"f.py"})

    def pull_rebase_with_conflict(self, *pull_args: str) -> None:
        """A pre-task local commit and a teammate's commit both change f.py; theirs adds g.py."""
        self.commit_file("f.py", "base\n")
        self.git("push", "-q", "origin", "HEAD")
        self.mate_git("pull", "-q")
        self.commit_file("f.py", "local\n")
        self.snapshot()
        self.mate_push({"f.py": "theirs\n", "g.py": "g\n"})
        result = subprocess.run(
            ["git", "-C", str(self.repo), "pull", "-q", "--no-edit", *pull_args],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0, "the pull must stop on a conflict")

    def finish_rebase_with_edit(self) -> None:
        self.write_file("f.py", "resolved\n")
        self.record_edit(str(self.repo / "f.py"))
        self.git("add", "-A")
        self.run_in(self.repo, "-c", "core.editor=true", "rebase", "--continue")

    def test_pull_rebase_conflict_fixed_by_edit_is_reviewed(self) -> None:
        """R-E (review 2): `pull --rebase` replays steps; the edited file counts, g.py does not."""
        self.pull_rebase_with_conflict("--rebase")
        self.finish_rebase_with_edit()
        self.assertEqual(self.listed(), {"f.py"})

    def test_pull_dash_r_conflict_fixed_by_edit_is_reviewed(self) -> None:
        """R-F (review 2): `pull -r` has no `--rebase` in its subject; `rebase (continue)` is."""
        self.pull_rebase_with_conflict("-r")
        self.finish_rebase_with_edit()
        self.assertEqual(self.listed(), {"f.py"})

    def test_configured_pull_rebase_conflict_fixed_by_edit_is_reviewed(self) -> None:
        """R-G (review 2): pull.rebase=true in the config, plain `git pull`."""
        self.git("config", "pull.rebase", "true")
        self.pull_rebase_with_conflict()
        self.finish_rebase_with_edit()
        self.assertEqual(self.listed(), {"f.py"})

    def test_is_replay_step_reads_the_subjects_git_writes(self) -> None:
        """R-H (review 2)"""
        cases = {
            "pull --rebase origin main (pick): x": True,
            "pull --rebase (start): checkout abc": True,
            "pull origin main: Fast-forward": False,
            "pull: Merge made by the 'ort' strategy.": False,
            "rebase (continue): x": True,
            "rebase (pick): x": True,
            "cherry-pick: x": True,
            "merge other: Fast-forward": False,
            "checkout: moving from a to b": False,
            "commit: x": False,
            "": False,
        }
        for subject, expected in cases.items():
            with self.subTest(subject=subject):
                self.assertIs(self.tool.is_replay_step(subject), expected)

    def test_rebase_conflict_fixed_without_edit_is_a_known_gap(self) -> None:
        """R-B: nothing shows who resolved it, so the replayed step is not the task's."""
        self.rebase_onto_conflicting_main()
        self.write_file("f.py", "resolved by a script\n")
        self.git("add", "-A")
        self.run_in(self.repo, "-c", "core.editor=true", "rebase", "--continue")
        self.assertEqual(self.listed(), set())

    def test_own_commit_moved_by_reset_and_cherry_pick_still_counts(self) -> None:
        """R-C (review major 2): the original commit is still a step of the reflog."""
        main_branch = self.branch_of(self.repo)
        before = self.head()
        self.commit_file("x.py", edited=True)
        own = self.head()
        self.git("reset", "-q", "--hard", before)
        self.git("checkout", "-q", "-b", "right-branch")
        self.git("cherry-pick", own)
        self.assertNotEqual(self.branch_of(self.repo), main_branch)
        self.assertEqual(self.listed(), {"x.py"})

    def test_a_clean_cherry_pick_is_not_reviewed(self) -> None:
        """T16"""
        self.git("checkout", "-q", "-b", "other")
        self.commit_file("z.py")
        self.git("checkout", "-q", "-")
        self.snapshot()
        self.git("cherry-pick", "other")
        self.assertEqual(self.listed(), set())

    def conflicted_cherry_pick(self) -> None:
        self.commit_file("f.py", "base\n")
        self.git("checkout", "-q", "-b", "other")
        self.commit_file("f.py", "other\n")
        self.commit_file("g.py", "g\n")
        self.git("checkout", "-q", "-")
        self.commit_file("f.py", "main\n")
        self.snapshot()
        result = subprocess.run(
            ["git", "-C", str(self.repo), "cherry-pick", "other~1"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)

    def test_cherry_pick_conflict_fixed_by_edit_then_continue(self) -> None:
        """T17: git records the finished pick as "commit (cherry-pick)", which counts as own."""
        self.conflicted_cherry_pick()
        self.write_file("f.py", "resolved\n")
        self.record_edit(str(self.repo / "f.py"))
        self.git("add", "-A")
        self.run_in(self.repo, "-c", "core.editor=true", "cherry-pick", "--continue")
        self.assertTrue(self.reflog_subjects()[0].startswith("commit (cherry-pick)"))
        self.assertEqual(self.listed(), {"f.py"})

    def test_cherry_pick_finished_by_plain_commit_counts_as_own(self) -> None:
        """T18"""
        self.conflicted_cherry_pick()
        self.write_file("f.py", "resolved\n")
        self.git("add", "-A")
        self.run_in(self.repo, "commit", "-q", "-m", "picked by hand")
        self.assertTrue(self.reflog_subjects()[0].startswith("commit"))
        self.assertEqual(self.listed(), {"f.py"})

    def test_a_revert_counts_as_own_work(self) -> None:
        """T19"""
        self.commit_file("r.py", "v1\n")
        self.snapshot()
        self.git("revert", "--no-edit", "HEAD")
        self.assertEqual(self.listed(), {"r.py"})

    def test_unknown_reflog_actions_count_as_own(self) -> None:
        """T20: `git am` records "am: ..." which is not a known incoming action."""
        self.git("checkout", "-q", "-b", "other")
        self.commit_file("p.py")
        patch = self.git("format-patch", "-1", "--stdout")
        self.git("checkout", "-q", "-")
        self.snapshot()
        patch_file = self.scratch / "p.patch"
        patch_file.write_text(patch, encoding="utf-8")
        self.git("am", "-q", str(patch_file))
        self.assertEqual(self.listed(), {"p.py"})

    def test_reflog_action_parses_known_subjects(self) -> None:
        """T21"""
        cases = {
            "pull --rebase (pick): x": "pull",
            "merge origin/main: Fast-forward": "merge",
            "commit (amend): x": "commit",
            "commit (merge): x": "commit",
            "Rebase (finish): y": "rebase",
            "checkout: moving from a to b": "checkout",
            "reset: moving to HEAD~1": "reset",
            "cherry-pick: z": "cherry-pick",
            "revert: r": "revert",
            "": "",
            ":x": "",
            "  pull: x": "",  # git never writes one; an unknown action counts as own work
        }
        for subject, action in cases.items():
            with self.subTest(subject=subject):
                self.assertEqual(self.tool.reflog_action(subject), action)


# ---------------------------------------------------------------------------------------
class TestMovesOfHead(OwnWorkTestCase):
    def test_a_commit_undone_by_reset_is_not_reviewed(self) -> None:
        """T22"""
        before = self.head()
        self.commit_file("a.py")
        self.git("reset", "-q", "--hard", before)
        self.assertEqual(self.listed(), set())

    def test_only_commits_after_the_last_return_to_start_count(self) -> None:
        """T23"""
        before = self.head()
        self.commit_file("a.py")
        self.git("reset", "-q", "--hard", before)
        self.commit_file("b2.py")
        self.assertEqual(self.listed(), {"b2.py"})

    def test_resetting_to_an_older_commit_is_not_reviewed(self) -> None:
        """T24"""
        self.commit_file("c1.py")
        self.snapshot()
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.assertEqual(self.listed(), set())

    def test_soft_reset_of_pre_task_commit_counts_as_dirty(self) -> None:
        """T25"""
        self.commit_file("c1.py")
        self.snapshot()
        self.git("reset", "-q", "--soft", "HEAD~1")
        self.assertEqual(self.listed(), {"c1.py"})

    def test_switching_branch_is_not_reviewed(self) -> None:
        """T26b"""
        self.git("checkout", "-q", "-b", "other")
        self.commit_file("o.py")
        self.git("checkout", "-q", "-")
        self.snapshot()
        self.git("switch", "-q", "other")
        self.assertEqual(self.listed(), set())

    def test_commit_on_another_branch_then_back_is_not_counted(self) -> None:
        """T27: head is back where it started; a known gap, same as the old rule."""
        self.snapshot()
        self.git("switch", "-q", "-c", "side")
        self.commit_file("g.py", edited=True)
        self.git("switch", "-q", "-")
        self.assertEqual(self.listed(), set())

    def test_discarding_a_pre_task_dirty_file_counts(self) -> None:
        """T28"""
        self.write_file("app.py", "local work\n")
        self.snapshot()
        self.git("checkout", "--", "app.py")
        self.assertEqual(self.listed(), {"app.py"})

    def test_stash_and_pop_unchanged_is_not_reviewed(self) -> None:
        """T29"""
        self.write_file("app.py", "local work\n")
        self.snapshot()
        self.git("stash", "-q")
        self.git("stash", "pop", "-q")
        self.assertEqual(self.listed(), set())

    def test_stash_without_pop_counts_reverted_files(self) -> None:
        """T30"""
        self.write_file("app.py", "local work\n")
        self.snapshot()
        self.git("stash", "-q")
        self.assertEqual(self.listed(), {"app.py"})

    def test_detached_head_counts_only_own_commits(self) -> None:
        """T31"""
        self.commit_file("c0.py")
        self.commit_file("c1.py")
        self.snapshot()
        self.git("checkout", "-q", "HEAD~1")
        self.commit_file("d1.py")
        self.assertEqual(self.listed(), {"d1.py"})

    def test_linked_worktree_tells_pull_from_own_commit(self) -> None:
        """T32"""
        worktree = self.home / "work" / "wt"
        self.git("worktree", "add", "-q", str(worktree), "-b", "wtbranch")
        self.commit_file("on_main.py")
        main_branch = self.branch_of(self.repo)
        self.repo = worktree
        self.snapshot()
        self.git("merge", "-q", "--no-edit", main_branch)
        self.assertEqual(self.listed(), set())
        self.commit_file("own.py")
        self.assertEqual(self.listed(), {"own.py"})

    def test_a_first_commit_in_an_empty_repo_is_reviewed(self) -> None:
        """T42"""
        self.use_repo(self.home / "work" / "empty")
        self.snapshot()
        self.commit_file("n.py")
        self.assertEqual(self.listed(), {"n.py"})

    def test_untracked_file_in_empty_repo_counts(self) -> None:
        """T43"""
        self.use_repo(self.home / "work" / "empty2")
        self.snapshot()
        self.write_file("n.py")
        self.assertEqual(self.listed(), {"n.py"})

    def test_start_at_oldest_reflog_entry(self) -> None:
        """T72"""
        self.use_repo(self.home / "work" / "fresh")
        self.commit_file("first.py")
        self.snapshot()
        self.commit_file("second.py")
        self.assertEqual(self.listed(), {"second.py"})

    def test_sha256_repository_tells_pull_from_own_commit(self) -> None:
        """T68"""
        probe = subprocess.run(
            ["git", "init", "-q", "--object-format=sha256", str(self.home / "probe")],
            capture_output=True,
            check=False,
        )
        if probe.returncode != 0:
            self.skipTest("this git has no sha256 object format")
        self.use_repo(self.home / "work" / "sha256", "--object-format=sha256")
        self.commit_file("base.py")
        self.git("checkout", "-q", "-b", "other")
        self.commit_file("o.py")
        self.git("checkout", "-q", "-")
        self.snapshot()
        self.git("merge", "-q", "--no-edit", "other")
        self.commit_file("own.py")
        self.assertEqual(self.listed(), {"own.py"})


# ---------------------------------------------------------------------------------------
class TestWhenGitCannotTell(OwnWorkTestCase):
    def test_without_a_reflog_everything_counts(self) -> None:
        """T33"""
        self.git("config", "core.logAllRefUpdates", "false")
        shutil.rmtree(self.repo / ".git" / "logs", ignore_errors=True)
        self.snapshot()
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.assertEqual(self.listed(), {"b.py"})

    def test_an_expired_reflog_falls_back_to_counting_everything(self) -> None:
        """T34"""
        self.mate_push({"b.py": "y = 1\n"})
        self.pull()
        self.git("reflog", "expire", "--expire=now", "--all")
        self.assertEqual(self.listed(), {"b.py"})

    def test_a_malformed_or_option_like_head_is_never_passed_to_git(self) -> None:
        """T35"""
        state_path = self.claude_dir / "model-profile" / "review" / f"{SESSION}.json"
        pwned = self.scratch / "pwned"
        for number, bad in enumerate(
            ("a" * 39, "A" * 40, "HEAD", f"--output={pwned}", "a" * 41)
        ):
            with self.subTest(head=bad):
                state = json.loads(state_path.read_text())
                state["fingerprint"]["head"] = bad
                state_path.write_text(json.dumps(state), encoding="utf-8")
                self.mate_push({f"x{number}.py": "1\n"})
                self.pull()
                self.assertEqual(self.listed(), set())
                self.assertFalse(
                    pwned.exists(), "git was handed the value as an option"
                )

    def own_paths(self, log: str, before: str, after: str, edited=frozenset()):
        with mock.patch.object(self.tool, "run_git", return_value=log):
            return self.tool.own_commit_paths(str(self.repo), before, after, edited)

    def test_the_reflog_walk_never_runs_signature_programs(self) -> None:
        """R-D (review minor 4): log.showSignature plus gpg.program must not run for the walk."""
        seen: list[tuple[str, ...]] = []

        def record(_root: str, *args: str) -> str | None:
            seen.append(args)
            return None

        with mock.patch.object(self.tool, "run_git", side_effect=record):
            self.tool.own_commit_paths(str(self.repo), SHA_A, SHA_B)
        self.assertIn("--no-show-signature", seen[0])

    def test_reflog_not_matching_head_falls_back(self) -> None:
        """T36"""
        log = reflog_output([(SHA_C, "commit: x"), (SHA_A, "commit: base")])
        self.assertIsNone(self.own_paths(log, SHA_A, SHA_B))

    def test_malformed_reflog_record_gives_none(self) -> None:
        """T37"""
        for log in (
            f"{SHA_B}\0",  # no separator
            f"{'b' * 10}{UNIT_SEPARATOR}commit: x\0",  # short sha
        ):
            with self.subTest(log=log):
                self.assertIsNone(self.own_paths(log, SHA_A, SHA_B))
        padded = (
            f"\n{SHA_B}{UNIT_SEPARATOR}commit: x\0{SHA_A}{UNIT_SEPARATOR}commit: base\0"
        )
        with mock.patch.object(self.tool, "git_names", return_value={"f.py"}):
            self.assertEqual(self.own_paths(padded, SHA_A, SHA_B), {"f.py"})

    def test_a_reflog_entry_with_an_empty_subject_is_not_malformed(self) -> None:
        """T37b: a linked worktree's first entry has no subject; the separator is not trimmed."""
        log = f"{SHA_B}{UNIT_SEPARATOR}commit: x\0{SHA_A}{UNIT_SEPARATOR}\0"
        with mock.patch.object(self.tool, "git_names", return_value={"f.py"}):
            self.assertEqual(self.own_paths(log, SHA_A, SHA_B), {"f.py"})

    def test_reflog_read_failure_gives_none(self) -> None:
        """T38"""
        with mock.patch.object(self.tool, "run_git", return_value=None):
            self.assertIsNone(self.tool.own_commit_paths(str(self.repo), SHA_A, SHA_B))
        self.assertIsNone(self.own_paths("", SHA_A, SHA_B))

    def test_a_failed_step_diff_falls_back(self) -> None:
        """T39"""
        log = reflog_output([(SHA_B, "commit: x"), (SHA_A, "commit: base")])
        with mock.patch.object(self.tool, "git_names", return_value=None):
            self.assertIsNone(self.own_paths(log, SHA_A, SHA_B))

    def test_a_failed_range_diff_still_counts_the_own_commits(self) -> None:
        """T39b: when git cannot list the range, the files of the own commits are all there is."""
        with (
            mock.patch.object(self.tool, "git_names", return_value=None),
            mock.patch.object(self.tool, "own_commit_paths", return_value={"own.py"}),
        ):
            result = self.tool.changed_paths(
                self.fingerprint(SHA_A), self.fingerprint(SHA_B), []
            )
        self.assertEqual(result, {"own.py"})

    def test_missing_start_commit_does_not_crash(self) -> None:
        """T40"""
        before = self.fingerprint(SHA_A)
        after = self.fingerprint(self.head())
        self.assertEqual(self.tool.changed_paths(before, after, []), set())

    def test_reflog_is_not_read_when_head_did_not_move(self) -> None:
        """T41"""
        same = self.head()
        with mock.patch.object(
            self.tool, "own_commit_paths", side_effect=AssertionError("read the reflog")
        ):
            result = self.tool.changed_paths(
                self.fingerprint(same), self.fingerprint(same), []
            )
        self.assertEqual(result, set())

    def test_start_commit_beyond_the_reflog_cap_falls_back(self) -> None:
        """T44"""
        cap = self.tool.REFLOG_MAX_ENTRIES
        filler = [(SHA_C, f"checkout: step {n}") for n in range(cap - 2)]
        inside = reflog_output(
            [(SHA_B, "commit: new"), *filler, (SHA_A, "commit: base")]
        )
        cut = reflog_output([(SHA_B, "commit: new"), *filler])
        with mock.patch.object(self.tool, "git_names", return_value={"own.py"}):
            self.assertEqual(self.own_paths(inside, SHA_A, SHA_B), {"own.py"})
        self.assertIsNone(self.own_paths(cut, SHA_A, SHA_B))

    def test_own_step_cap_edge(self) -> None:
        """T45"""
        limit = self.tool.OWN_STEP_DIFF_MAX

        def log_with(count: int) -> str:
            shas = [f"{n:040x}" for n in range(count + 1)]
            entries = [(shas[n], f"commit: {n}") for n in range(count, 0, -1)]
            return reflog_output([*entries, (shas[0], "commit: base")])

        with mock.patch.object(self.tool, "git_names", return_value={"own.py"}):
            at_limit = self.own_paths(log_with(limit), f"{0:040x}", f"{limit:040x}")
            over = self.own_paths(log_with(limit + 1), f"{0:040x}", f"{limit + 1:040x}")
        self.assertEqual(at_limit, {"own.py"})
        self.assertIsNone(over)

    def test_replay_step_cap_falls_back_only_when_the_task_edited_something(
        self,
    ) -> None:
        """R-I (review 2): 21 replayed picks are diffed only when there is an edit to look for."""
        limit = self.tool.OWN_STEP_DIFF_MAX
        count = limit + 1
        shas = [f"{n:040x}" for n in range(count + 1)]
        entries = [(shas[n], f"rebase (pick): {n}") for n in range(count, 0, -1)]
        log = reflog_output([*entries, (shas[0], "commit: base")])
        before, after = f"{0:040x}", f"{count:040x}"
        with mock.patch.object(self.tool, "git_names", return_value={"f.py", "g.py"}):
            self.assertIsNone(self.own_paths(log, before, after, frozenset({"f.py"})))
            self.assertEqual(self.own_paths(log, before, after, frozenset()), set())
        at_limit = reflog_output(
            [*entries[1:], (shas[0], "commit: base")]
        )  # exactly `limit` replayed steps
        with mock.patch.object(self.tool, "git_names", return_value={"f.py", "g.py"}):
            self.assertEqual(
                self.own_paths(at_limit, before, f"{limit:040x}", frozenset({"f.py"})),
                {"f.py"},
            )

    def test_own_change_cancelled_by_incoming_is_not_counted(self) -> None:
        """T70"""
        with (
            mock.patch.object(self.tool, "git_names", return_value=set()),
            mock.patch.object(self.tool, "own_commit_paths", return_value={"h.py"}),
        ):
            result = self.tool.changed_paths(
                self.fingerprint(SHA_A), self.fingerprint(SHA_B), []
            )
        self.assertEqual(result, set())

    def test_changed_paths_default_edited_files(self) -> None:
        """T66"""
        before, after = self.fingerprint(SHA_A), self.fingerprint(SHA_A, {"f.py": "d"})
        self.assertEqual(
            self.tool.changed_paths(before, after),
            self.tool.changed_paths(before, after, []),
        )

    def test_old_state_file_still_loads(self) -> None:
        """T67"""
        raw = self.fingerprint(self.head(), {"app.py": "d"}).to_json()
        loaded = self.tool.TreeFingerprint.from_json(raw)
        self.assertEqual(loaded, self.fingerprint(self.head(), {"app.py": "d"}))
        self.assertIsNone(
            self.tool.TreeFingerprint.from_json({**raw, "head": "--output=x"})
        )
        self.assertIsNotNone(self.tool.TreeFingerprint.from_json({**raw, "head": ""}))


# ---------------------------------------------------------------------------------------
class TestWhatTheTaskEditedItself(OwnWorkTestCase):
    def test_an_edit_reverted_to_the_original_is_not_reviewed(self) -> None:
        """T48"""
        self.write_file("app.py", "print('changed')\n")
        self.record_edit(str(self.repo / "app.py"))
        self.write_file("app.py", "print('v1')\n")
        self.record_edit(str(self.repo / "app.py"))
        self.assertEqual(self.listed(), set())

    def test_a_bash_edit_reverted_is_not_reviewed(self) -> None:
        """T49"""
        self.write_file("app.py", "print('changed')\n")
        self.write_file("app.py", "print('v1')\n")
        self.assertEqual(self.listed(), set())

    def mid_task_message(self, prompt: object, text: str = "also do this") -> None:
        """A message typed while Claude works: a queued row, and the prompt hook runs."""
        self.entries.append(
            {
                "type": "attachment",
                "attachment": {
                    "type": "queued_command",
                    "prompt": prompt,
                    "origin": {"kind": "human"},
                    "commandMode": "prompt",
                    "humanTurn": True,
                },
            }
        )
        self.write_transcript()
        result = self.hook(
            "prompt-start",
            self.payload(hook_event_name="UserPromptSubmit", prompt=text),
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_edit_before_a_mid_task_message_is_still_reviewed(self) -> None:
        """T51"""
        self.write_file("app.py", "print('edited')\n")
        self.record_edit(str(self.repo / "app.py"))
        self.mid_task_message("also do this")
        self.assertEqual(self.listed(), {"app.py"})

    def test_edit_before_a_list_prompt_message_is_still_reviewed(self) -> None:
        """T52"""
        self.write_file("app.py", "print('edited')\n")
        self.record_edit(str(self.repo / "app.py"))
        self.mid_task_message([{"type": "text", "text": "also do this"}])
        self.assertEqual(self.listed(), {"app.py"})

    def test_committed_edit_before_mid_task_message_gap(self) -> None:
        """T53: a known gap, written down so it cannot change unnoticed."""
        self.commit_file("app.py", "print('edited')\n", edited=True)
        self.mid_task_message("also do this")
        self.assertEqual(self.listed(), set())

    def test_bash_edit_before_mid_task_message_is_invisible(self) -> None:
        """T54: a known gap: nothing in the transcript shows a shell edit."""
        self.write_file("app.py", "print('by shell')\n")
        self.mid_task_message("also do this")
        self.assertEqual(self.listed(), set())

    def test_unnormalised_relative_edit_path(self) -> None:
        """T57"""
        self.write_file("app.py", "print('edited')\n")
        self.record_edit("src/../app.py")
        self.mid_task_message("also do this")
        self.assertEqual(self.listed(), {"app.py"})

    def test_symlinked_absolute_edit_path_maps_into_repo(self) -> None:
        """T58"""
        link = self.home / "work" / "linked"
        link.symlink_to(self.repo)
        self.write_file("app.py", "print('edited')\n")
        self.record_edit(str(link / "app.py"))
        self.mid_task_message("also do this")
        self.assertEqual(self.listed(), {"app.py"})

    def test_in_repo_symlink_to_outside_is_not_inside(self) -> None:
        """T59"""
        outside = self.home / "elsewhere"
        outside.mkdir()
        (self.repo / "ext").symlink_to(outside)
        found = self.tool.edits_inside_root(
            str(self.repo), [str(self.repo / "ext" / "f.txt")]
        )
        self.assertEqual(found, set())

    def test_odd_file_names_in_commits_and_pulls(self) -> None:
        """T60"""
        odd = ["a b.txt", "é.txt", "n\nl.txt"]
        self.mate_push({"theirs é.txt": "1\n"})
        before = self.head()
        self.pull()
        for name in odd:
            self.commit_file(name)
        own = self.tool.own_commit_paths(str(self.repo), before, self.head())
        self.assertEqual(own, set(odd))

    def test_edit_beyond_fingerprint_cap(self) -> None:
        """T61: past the cap neither the dirty list nor the edit rule can see the file."""
        cap = self.tool.FINGERPRINT_MAX_FILES
        for number in range(cap + 50):
            self.write_file(f"bulk/f{number:05d}.txt", "x\n")
        self.write_file("zzz_last.txt", "edited\n")
        self.record_edit(str(self.repo / "zzz_last.txt"))
        self.assertNotIn("zzz_last.txt", self.listed())

    def test_gate_is_fast_with_a_long_reflog(self) -> None:
        """T63"""
        old = "0" * 40
        lines = [
            f"{old} {old} Test <t@e> 1700000000 +0000\tcommit: filler {n}\n"
            for n in range(LONG_REFLOG_LINES)
        ]
        log = self.repo / ".git" / "logs" / "HEAD"
        log.write_text("".join(lines) + log.read_text(), encoding="utf-8")
        self.mate_push({"b.py": "1\n"})
        self.pull()
        started = time.monotonic()
        self.assertEqual(self.listed(), set())
        self.assertLess(time.monotonic() - started, GATE_SECONDS_LIMIT)


# ---------------------------------------------------------------------------------------
class TestReviewRoundStaysInsideTheTask(OwnWorkTestCase):
    SCOPE_SENTENCE = "any other file goes in your final answer for the user to decide"

    def test_the_first_review_request_keeps_fixes_inside_the_task(self) -> None:
        """S01"""
        self.write_file("app.py", "print('v2')\n")
        reason = self.assert_blocks_for(self.gate(), "code-reviewer")
        self.assertIn(self.SCOPE_SENTENCE, reason)

    def test_the_request_after_changes_required_keeps_fixes_inside_the_task(
        self,
    ) -> None:
        """S02"""
        self.write_file("app.py", "print('v2')\n")
        self.record_edit(str(self.repo / "app.py"))
        self.record_agent(
            "code-reviewer", "Major: x.\nVERDICT: CHANGES REQUIRED", "review-1"
        )
        decision = self.gate()
        self.assertIsNotNone(decision)
        assert decision is not None
        reason = decision["reason"]
        self.assertIn("again on the updated diff", reason)
        self.assertIn(self.SCOPE_SENTENCE, reason)

    def test_more_than_eight_files_are_all_covered_by_the_review(self) -> None:
        """S04 (review major 3): the note must not narrow the review to the files shown."""
        for number in range(10):
            self.write_file(f"mine{number}.py", f"x = {number}\n")
        reason = self.assert_blocks_for(self.gate(), "deep-reasoner")
        self.assertIn("and 2 more", reason)
        self.assertIn(
            "covers every file this task changed (the full `git diff`)", reason
        )
        self.assertNotIn("only at the files listed", reason)

    def test_an_incoming_file_is_not_named_in_the_review_request(self) -> None:
        """S03: the list the reviewer is asked to look at holds only this task's files."""
        self.mate_push({"theirs.py": "1\n"})
        self.pull()
        self.write_file("mine.py")
        reason = self.assert_blocks_for(self.gate(), "code-reviewer")
        self.assertIn("`mine.py`", reason)
        self.assertNotIn("theirs.py", reason)


if __name__ == "__main__":
    unittest.main()
