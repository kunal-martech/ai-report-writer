import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace

from ai_report_writer import cli
from ai_report_writer.models import (AnthropicModel, ApiError, DEFAULT_MODEL, MAX_TOKENS, estimate_cost, redact)
from tests.helpers import SAMPLES, TmpDirMixin, good_draft, write_csv


def run_cli(argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(argv, **kw)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class FakeClient:
    """Mimics anthropic.Anthropic().messages.create."""
    def __init__(self, replies=None, exc=None):
        self.replies, self.exc, self.calls = list(replies or []), exc, []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc:
            raise self.exc
        text, stop = self.replies.pop(0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=stop)


def real_good_draft():
    """A draft that passes validation for the sample data (taken from a clean mock run)."""
    from ai_report_writer.csvio import read_table
    from ai_report_writer.facts import build_facts
    from ai_report_writer.models import MockModel
    t = lambda n: read_table(os.path.join(SAMPLES, n))
    fs = build_facts(t("current-Queries.csv"), t("previous-Queries.csv"), t("current-Pages.csv"), t("previous-Pages.csv"))
    return MockModel(fs, "clean")._draft(False)


class Redaction(unittest.TestCase):
    def test_redacts_anthropic_key(self):
        self.assertEqual(redact("bad key sk-ant-api03-AbC_123-xyz here"), "bad key [redacted] here")

    def test_redacts_generic_sk_key(self):
        self.assertNotIn("abcdefghijklmnop", redact("key=sk-abcdefghijklmnop1234"))

    def test_redacts_header_value(self):
        out = redact("headers {'x-api-key': 'topsecretvalue'}")
        self.assertNotIn("topsecretvalue", out)

    def test_redacts_bearer(self):
        self.assertNotIn("tok123456", redact("Authorization: Bearer tok123456"))

    def test_redacts_env_key_value(self):
        os.environ["ANTHROPIC_API_KEY"] = "custom-secret-value-99"
        try:
            self.assertNotIn("custom-secret-value-99", redact("oops custom-secret-value-99 leaked"))
        finally:
            del os.environ["ANTHROPIC_API_KEY"]

    def test_plain_text_untouched(self):
        self.assertEqual(redact("nothing secret"), "nothing secret")


class RealModelWithFakeClient(unittest.TestCase):
    def test_call_parameters(self):
        c = FakeClient([("hello", "end_turn")])
        out = AnthropicModel(client=c).generate("SYS", "USER")
        kw = c.calls[0]
        self.assertEqual(kw["model"], DEFAULT_MODEL)
        self.assertEqual(DEFAULT_MODEL, "claude-sonnet-5-5")
        self.assertEqual(kw["max_tokens"], MAX_TOKENS)
        self.assertEqual(MAX_TOKENS, 3000)
        self.assertNotIn("temperature", kw)
        self.assertEqual(kw["system"], "SYS")
        self.assertEqual(kw["messages"], [{"role": "user", "content": "USER"}])
        self.assertEqual(out.text, "hello")

    def test_stop_reason_passed_through(self):
        out = AnthropicModel(client=FakeClient([("x", "max_tokens")])).generate("s", "u")
        self.assertEqual(out.stop_reason, "max_tokens")

    def test_non_text_blocks_ignored(self):
        c = FakeClient()
        c.create = lambda **k: SimpleNamespace(
            content=[SimpleNamespace(type="thinking", thinking="t"), SimpleNamespace(type="text", text="hi")],
            stop_reason="end_turn")
        self.assertEqual(AnthropicModel(client=c).generate("s", "u").text, "hi")

    def test_api_exception_becomes_redacted_apierror(self):
        c = FakeClient(exc=RuntimeError("401 invalid key sk-ant-api03-SECRETSECRET"))
        with self.assertRaises(ApiError) as ctx:
            AnthropicModel(client=c).generate("s", "u")
        self.assertNotIn("SECRETSECRET", str(ctx.exception))
        self.assertIn("RuntimeError", str(ctx.exception))

    def test_cost_ceiling_grows_with_calls(self):
        a = estimate_cost("s" * 3000, "u" * 9000, 1)
        b = estimate_cost("s" * 3000, "u" * 9000, 3)
        self.assertGreater(b, a)
        self.assertLess(b, 0.5)

    def test_cost_ceiling_includes_full_output(self):
        self.assertGreaterEqual(estimate_cost("", "", 1), 3000 * 10 / 1e6)


class CliMock(TmpDirMixin, unittest.TestCase):
    def args(self, *extra):
        return ["--mock", "--dir", SAMPLES, "--out", os.path.join(self.tmp, "out")] + list(extra)

    def test_flaky_mock_exit_0_and_two_attempts(self):
        code, out, _ = run_cli(self.args())
        self.assertEqual(code, 0)
        self.assertIn("[MOCK] attempt 1: FAILED", out)
        self.assertIn("[MOCK] attempt 2: passed", out)

    def test_outputs_written(self):
        run_cli(self.args("--client", "Example Shoes"))
        for name in ("report.md", "report.html", "facts.json", "run-log.json"):
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "out", name)), name)

    def test_outputs_labelled_mock(self):
        run_cli(self.args())
        for name in ("report.md", "report.html"):
            with open(os.path.join(self.tmp, "out", name), encoding="utf-8") as fh:
                self.assertIn("MOCK", fh.read())

    def test_run_log_records_attempts(self):
        run_cli(self.args())
        with open(os.path.join(self.tmp, "out", "run-log.json")) as fh:
            log = json.load(fh)
        self.assertTrue(log["mock"])
        self.assertEqual(len(log["attempts"]), 2)

    def test_stubborn_exits_1_but_writes_draft_with_errors(self):
        code, out, _ = run_cli(self.args("--mock-mode", "stubborn"))
        self.assertEqual(code, 1)
        with open(os.path.join(self.tmp, "out", "report.md"), encoding="utf-8") as fh:
            md = fh.read()
        self.assertIn("VALIDATION FAILED", md)
        self.assertIn("unknown\\_id", md)

    def test_clean_mode_single_attempt(self):
        code, out, _ = run_cli(self.args("--mock-mode", "clean"))
        self.assertEqual(code, 0)
        self.assertNotIn("attempt 2", out)

    def test_max_retries_zero_with_flaky_fails(self):
        code, _, _ = run_cli(self.args("--max-retries", "0"))
        self.assertEqual(code, 1)

    def test_explicit_run_subcommand(self):
        code, _, _ = run_cli(["run"] + self.args())
        self.assertEqual(code, 0)

    def test_notes_file_read(self):
        p = os.path.join(self.tmp, "notes.txt")
        with open(p, "w") as fh:
            fh.write("Migrated the blog.")
        self.assertEqual(run_cli(self.args("--notes", p))[0], 0)

    def test_missing_notes_file_exit_2(self):
        self.assertEqual(run_cli(self.args("--notes", os.path.join(self.tmp, "none.txt")))[0], 2)


class CliBadInput(TmpDirMixin, unittest.TestCase):
    def test_no_input_args_exit_2(self):
        code, _, err = run_cli(["--mock"])
        self.assertEqual(code, 2)
        self.assertIn("--dir", err)

    def test_missing_file_exit_2(self):
        code, _, err = run_cli(["--mock", "--dir", self.tmp])
        self.assertEqual(code, 2)
        self.assertIn("cannot open", err)

    def test_bad_csv_exit_2(self):
        for n in ("current-Queries.csv", "previous-Queries.csv", "current-Pages.csv", "previous-Pages.csv"):
            write_csv(self.tmp, n, ["x,notanumber,5,1%,3"])
        self.assertEqual(run_cli(["--mock", "--dir", self.tmp])[0], 2)

    def test_unknown_flag_exit_2(self):
        self.assertEqual(run_cli(["--bogus"])[0], 2)

    def test_bad_max_retries_exit_2(self):
        self.assertEqual(run_cli(["--mock", "--dir", SAMPLES, "--max-retries", "9", "--out", self.tmp])[0], 2)

    def test_nothing_written_on_bad_input(self):
        out = os.path.join(self.tmp, "o")
        run_cli(["--mock", "--dir", self.tmp, "--out", out])
        self.assertFalse(os.path.exists(out))


class CliRealMode(TmpDirMixin, unittest.TestCase):
    def args(self, *extra):
        return ["--dir", SAMPLES, "--out", os.path.join(self.tmp, "out")] + list(extra)

    def test_prints_call_count_and_ceiling_and_declines(self):
        c = FakeClient([(real_good_draft(), "end_turn")])
        code, out, _ = run_cli(self.args(), client=c, input_fn=lambda p: "n")
        self.assertEqual(code, 2)
        self.assertIn("up to 3 API calls", out)
        self.assertRegex(out, r"cost ceiling about \$\d+\.\d\d")
        self.assertEqual(c.calls, [])

    def test_empty_answer_defaults_to_no(self):
        c = FakeClient()
        run_cli(self.args(), client=c, input_fn=lambda p: "")
        self.assertEqual(c.calls, [])

    def test_eof_on_prompt_is_no(self):
        def eof(_):
            raise EOFError
        c = FakeClient()
        run_cli(self.args(), client=c, input_fn=eof)
        self.assertEqual(c.calls, [])

    def test_yes_answer_runs(self):
        c = FakeClient([(real_good_draft(), "end_turn")])
        code, out, _ = run_cli(self.args(), client=c, input_fn=lambda p: "y")
        self.assertEqual(code, 0)
        self.assertEqual(len(c.calls), 1)
        self.assertNotIn("MOCK", out)

    def test_yes_flag_skips_prompt(self):
        def boom(_):
            raise AssertionError("should not prompt")
        c = FakeClient([(real_good_draft(), "end_turn")])
        self.assertEqual(run_cli(self.args("--yes"), client=c, input_fn=boom)[0], 0)

    def test_real_report_not_labelled_mock(self):
        c = FakeClient([(real_good_draft(), "end_turn")])
        run_cli(self.args("--yes"), client=c)
        with open(os.path.join(self.tmp, "out", "report.html"), encoding="utf-8") as fh:
            page = fh.read()
        self.assertNotIn("MOCK", page)
        self.assertIn("DRAFT", page)

    def test_validation_retry_in_real_mode(self):
        c = FakeClient([("Clicks grew 5%.", "end_turn"), (real_good_draft(), "end_turn")])
        code, _, _ = run_cli(self.args("--yes"), client=c)
        self.assertEqual(code, 0)
        self.assertEqual(len(c.calls), 2)
        self.assertIn("FAILED THESE CHECKS", c.calls[1]["messages"][0]["content"])

    def test_still_failing_exit_1_after_three_calls(self):
        c = FakeClient([("Clicks grew 5%.", "end_turn")] * 3)
        code, _, _ = run_cli(self.args("--yes"), client=c)
        self.assertEqual(code, 1)
        self.assertEqual(len(c.calls), 3)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "out", "report.md")))

    def test_max_tokens_stop_is_failed_attempt(self):
        c = FakeClient([(real_good_draft(), "max_tokens"), (real_good_draft(), "end_turn")])
        code, _, _ = run_cli(self.args("--yes"), client=c)
        self.assertEqual(code, 0)
        self.assertEqual(len(c.calls), 2)

    def test_api_failure_exit_3_and_key_redacted(self):
        c = FakeClient(exc=RuntimeError("auth failed for sk-ant-api03-LEAKYLEAKY"))
        code, _, err = run_cli(self.args("--yes"), client=c)
        self.assertEqual(code, 3)
        self.assertNotIn("LEAKYLEAKY", err)
        self.assertIn("redacted", err)

    def test_api_failure_writes_no_report(self):
        c = FakeClient(exc=RuntimeError("down"))
        run_cli(self.args("--yes"), client=c)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out")))

    def test_model_flag_passed(self):
        c = FakeClient([(real_good_draft(), "end_turn")])
        run_cli(self.args("--yes", "--model", "claude-haiku-5-5"), client=c)
        self.assertEqual(c.calls[0]["model"], "claude-haiku-5-5")


class EvalCommand(unittest.TestCase):
    def test_eval_runs_and_matches(self):
        code, out, _ = run_cli(["eval"])
        self.assertEqual(code, 1)  # one known false positive is kept in the eval set on purpose
        self.assertIn("clean-noun-gain-loss-before-number", out)
        self.assertIn("precision", out)
        self.assertIn("raw_digit", out)

    def test_eval_bad_dir_exit_2(self):
        self.assertEqual(run_cli(["eval", "--cases", "/nonexistent-dir-xyz"])[0], 2)


if __name__ == "__main__":
    unittest.main()


class LazyImport(TmpDirMixin, unittest.TestCase):
    def test_package_import_does_not_load_sdk(self):
        import subprocess, sys
        code = "import sys, ai_report_writer.cli; print('anthropic' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(SAMPLES),
                             stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
        self.assertEqual(out, "False")

    def test_mock_run_never_imports_sdk(self):
        import sys
        sys.modules.pop("anthropic", None)
        run_cli(["--mock", "--dir", SAMPLES, "--out", os.path.join(self.tmp, "o")])
        self.assertNotIn("anthropic", sys.modules)

    def test_missing_sdk_exit_3(self):
        import sys
        saved = sys.modules.get("anthropic", "absent")
        sys.modules["anthropic"] = None  # makes `import anthropic` raise ImportError
        try:
            code, _, err = run_cli(["--dir", SAMPLES, "--yes", "--out", os.path.join(self.tmp, "o")])
        finally:
            if saved == "absent":
                del sys.modules["anthropic"]
            else:
                sys.modules["anthropic"] = saved
        self.assertEqual(code, 3)
        self.assertIn("anthropic", err)
