"""Routing that went off because a model was chosen says so, once per conversation.

While it is off nothing plans, designs tests or reviews. Automatic off removes every routing hook,
so a separate hook is registered at that moment to carry the notice; `on`, `off` and uninstall
remove it again.
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from paths import PROFILE_CLI
from test_model_profile import SandboxTestCase

EXIT_OK = 0
NOTICE_START = "Claude Model Profile: routing is OFF because a model was chosen"
NOTICE_COMMAND = (
    'python3 -I "$HOME/.claude/bin/model-profile" off-notice 2>/dev/null || true'
)
NOTICE_EVENTS = ("SessionStart", "UserPromptSubmit")
SESSION = "chat-1"
OTHER_SESSION = "chat-2"
CHOSEN_MODEL = "opus"
USER_HOOK = {"hooks": [{"type": "command", "command": "echo mine"}]}


class OffNoticeTestCase(SandboxTestCase):
    def hook(self, command: str, payload: dict | str) -> subprocess.CompletedProcess:
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(
            [sys.executable, "-I", str(PROFILE_CLI), command],
            input=text,
            env={**os.environ, "HOME": str(self.home)},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def notice(
        self, session: object = SESSION, event: str = "UserPromptSubmit"
    ) -> dict:
        """What the registered notice hook prints for one conversation event."""
        result = self.hook(
            "off-notice", {"session_id": session, "hook_event_name": event}
        )
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def prompt_start(self, session: object = SESSION) -> dict:
        result = self.hook(
            "prompt-start",
            {
                "session_id": session,
                "hook_event_name": "UserPromptSubmit",
                "prompt": "hello",
                "cwd": str(self.home),
            },
        )
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def switch_off_by_choosing_a_model(self) -> None:
        self.assertEqual(self.run_cli("on").returncode, EXIT_OK)
        self.write_settings({**self.read_settings(), "model": CHOSEN_MODEL})
        result = self.hook("sync", '{"hook_event_name": "UserPromptSubmit"}')
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertFalse(self.state_path.exists(), "routing must be off now")

    def hook_commands(self, event: str) -> list[str]:
        groups = self.read_settings().get("hooks", {}).get(event, [])
        return [hook["command"] for group in groups for hook in group["hooks"]]

    @property
    def history_path(self) -> Path:
        return self.claude_dir / "model-profile" / "history.jsonl"


class TestTheNoticeHook(OffNoticeTestCase):
    def test_the_first_event_after_a_model_choice_is_told(self) -> None:
        self.switch_off_by_choosing_a_model()
        message = self.notice()["systemMessage"]
        self.assertTrue(message.startswith(NOTICE_START), message)
        self.assertIn("/model-profile on", message)

    def test_a_conversation_is_told_once_across_start_and_first_message(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.assertIn("systemMessage", self.notice(event="SessionStart"))
        self.assertEqual(self.notice(event="UserPromptSubmit"), {})
        self.assertEqual(self.notice(event="UserPromptSubmit"), {})

    def test_another_conversation_is_told_once_too(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.notice(SESSION)
        self.assertIn("systemMessage", self.notice(OTHER_SESSION))
        self.assertEqual(self.notice(OTHER_SESSION), {})

    def test_a_deliberate_off_is_not_nagged(self) -> None:
        self.run_cli("on")
        self.run_cli("off")
        self.assertEqual(self.notice(), {})

    def test_routing_on_means_no_notice(self) -> None:
        self.run_cli("on")
        self.assertEqual(self.notice(), {})

    def test_routing_that_is_on_is_never_called_off(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text("{}", encoding="utf-8")  # routing is on again
        self.assertEqual(self.notice(), {})

    def test_no_history_means_no_notice(self) -> None:
        self.assertEqual(self.notice(), {})

    def test_a_damaged_history_file_is_ignored(self) -> None:
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.write_bytes(b"\xff\xfe not json\n{broken\n")
        self.assertEqual(self.notice(), {})

    def test_a_non_object_last_line_is_ignored(self) -> None:
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.write_text("[1, 2]\n", encoding="utf-8")
        self.assertEqual(self.notice(), {})

    def test_a_long_history_only_needs_its_end(self) -> None:
        self.switch_off_by_choosing_a_model()
        old = '{"ts": "2026-01-01T00:00:00+00:00", "state": "on"}\n'
        text = self.history_path.read_text(encoding="utf-8")
        self.history_path.write_text(old * 5000 + text, encoding="utf-8")
        self.assertIn("systemMessage", self.notice())

    def test_without_a_usable_session_id_it_still_tells_and_does_not_crash(
        self,
    ) -> None:
        self.switch_off_by_choosing_a_model()
        self.assertIn("systemMessage", self.notice(session=None))
        self.assertIn("systemMessage", self.notice(session="../../escape"))

    def test_it_never_writes_outside_the_review_folder(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.notice("../../escape")
        self.assertFalse((self.claude_dir.parent / "escape.json").exists())
        self.assertFalse((self.claude_dir / "escape.json").exists())

    def test_bad_input_fails_open(self) -> None:
        self.switch_off_by_choosing_a_model()
        for text in ("", "not json", "[1]", "null"):
            with self.subTest(text=text):
                result = self.hook("off-notice", text)
                self.assertEqual(result.returncode, EXIT_OK)
                self.assertNotIn("Traceback", result.stderr)


class TestTheSwitchingMessage(OffNoticeTestCase):
    def test_the_message_that_switches_routing_off_keeps_its_own_notice(self) -> None:
        self.assertEqual(self.run_cli("on").returncode, EXIT_OK)
        self.write_settings({**self.read_settings(), "model": CHOSEN_MODEL})
        first = self.prompt_start()["systemMessage"]
        self.assertIn("Routing switched OFF", first)
        self.assertNotIn(NOTICE_START, first)
        self.assertEqual(self.notice(), {}, "already told on that message")

    def test_a_conversation_that_was_not_told_by_the_switch_still_is(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.assertIn("systemMessage", self.notice(OTHER_SESSION))


class TestRegistration(OffNoticeTestCase):
    """Automatic off removes every routing hook; the notice must survive that."""

    def test_the_notice_hook_is_registered_when_routing_goes_off_by_a_model_choice(
        self,
    ) -> None:
        self.switch_off_by_choosing_a_model()
        for event in NOTICE_EVENTS:
            self.assertEqual(self.hook_commands(event).count(NOTICE_COMMAND), 1, event)
        for event in ("Stop", "PreToolUse", "PostModelSwitch"):
            self.assertEqual(self.hook_commands(event), [], "routing hooks are gone")

    def test_it_is_not_duplicated_by_repeated_cycles(self) -> None:
        for _ in range(3):
            self.switch_off_by_choosing_a_model()
            self.assertEqual(self.run_cli("on").returncode, EXIT_OK)
        self.switch_off_by_choosing_a_model()
        for event in NOTICE_EVENTS:
            self.assertEqual(self.hook_commands(event).count(NOTICE_COMMAND), 1, event)

    def test_on_removes_it(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.assertEqual(self.run_cli("on").returncode, EXIT_OK)
        for event in NOTICE_EVENTS:
            self.assertNotIn(NOTICE_COMMAND, self.hook_commands(event), event)

    def test_a_deliberate_off_registers_nothing(self) -> None:
        self.run_cli("on")
        self.run_cli("off")
        for event in NOTICE_EVENTS:
            self.assertNotIn(NOTICE_COMMAND, self.hook_commands(event), event)

    def test_a_deliberate_off_after_an_automatic_one_removes_it(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.run_cli("on")
        self.run_cli("off")
        for event in NOTICE_EVENTS:
            self.assertNotIn(NOTICE_COMMAND, self.hook_commands(event), event)

    def test_uninstall_hooks_removes_it(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.assertEqual(self.hook("uninstall-hooks", "{}").returncode, EXIT_OK)
        for event in NOTICE_EVENTS:
            self.assertNotIn(NOTICE_COMMAND, self.hook_commands(event), event)

    def test_your_own_hooks_survive_all_of_it(self) -> None:
        settings = self.read_settings()
        settings["hooks"] = {event: [USER_HOOK] for event in NOTICE_EVENTS}
        self.write_settings(settings)
        self.switch_off_by_choosing_a_model()
        for event in NOTICE_EVENTS:
            self.assertIn(USER_HOOK, self.read_settings()["hooks"][event])
        self.run_cli("on")
        self.run_cli("off")
        for event in NOTICE_EVENTS:
            self.assertEqual(self.read_settings()["hooks"][event], [USER_HOOK], event)


class TestAnOffAfterAnAutomaticOff(OffNoticeTestCase):
    def test_a_deliberate_off_stops_the_notices(self) -> None:
        self.switch_off_by_choosing_a_model()
        result = self.run_cli("off")
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        for event in NOTICE_EVENTS:
            self.assertNotIn(NOTICE_COMMAND, self.hook_commands(event), event)
        self.assertEqual(self.notice(OTHER_SESSION), {})

    def test_a_second_off_changes_nothing_more(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.run_cli("off")
        before = self.read_settings()
        self.assertEqual(self.run_cli("off").returncode, EXIT_OK)
        self.assertEqual(self.read_settings(), before)

    def test_off_with_nothing_announced_leaves_your_hooks_alone(self) -> None:
        settings = self.read_settings()
        settings["hooks"] = {event: [USER_HOOK] for event in NOTICE_EVENTS}
        self.write_settings(settings)
        self.assertEqual(self.run_cli("off").returncode, EXIT_OK)
        for event in NOTICE_EVENTS:
            self.assertEqual(self.read_settings()["hooks"][event], [USER_HOOK])


class TestARoutingHookRefreshDropsTheNotice(OffNoticeTestCase):
    def test_install_hooks_while_routing_is_on_removes_a_leftover_notice_hook(
        self,
    ) -> None:
        self.switch_off_by_choosing_a_model()
        self.assertEqual(self.run_cli("on").returncode, EXIT_OK)
        settings = self.read_settings()
        for event in NOTICE_EVENTS:  # as left by an interrupted automatic off
            settings["hooks"][event].append(
                {"hooks": [{"type": "command", "command": NOTICE_COMMAND}]}
            )
        self.write_settings(settings)
        self.assertEqual(self.hook("install-hooks", "{}").returncode, EXIT_OK)
        for event in NOTICE_EVENTS:
            self.assertNotIn(NOTICE_COMMAND, self.hook_commands(event), event)


class TestAClaimThatFails(OffNoticeTestCase):
    def test_a_damaged_conversation_file_never_hides_the_switch_message(self) -> None:
        self.assertEqual(self.run_cli("on").returncode, EXIT_OK)
        review = self.claude_dir / "model-profile" / "review"
        review.mkdir(parents=True, exist_ok=True)
        (review / f"{SESSION}.json").write_text("{broken", encoding="utf-8")
        self.write_settings({**self.read_settings(), "model": CHOSEN_MODEL})
        message = self.prompt_start()["systemMessage"]
        self.assertIn("Routing switched OFF", message)


class TestOtherHooksStayQuiet(OffNoticeTestCase):
    def test_the_standards_hook_says_nothing_while_routing_is_off(self) -> None:
        self.switch_off_by_choosing_a_model()
        result = self.hook("context", {"hook_event_name": "SessionStart"})
        self.assertEqual((result.returncode, result.stdout), (EXIT_OK, ""))

    def test_prompt_start_adds_no_second_notice(self) -> None:
        self.switch_off_by_choosing_a_model()
        self.assertEqual(self.prompt_start(), {})


if __name__ == "__main__":
    unittest.main()
