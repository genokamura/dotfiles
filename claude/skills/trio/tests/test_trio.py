#!/usr/bin/env python3
"""Tests for trio.py: real git repositories, fake `codex` / `agy` on PATH.

Run: python3 claude/skills/trio/tests/test_trio.py
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

TRIO = Path(__file__).resolve().parent.parent / "scripts" / "trio.py"

# One fake serves both CLIs. FAKE_<SEAT> selects the behaviour of that seat.
FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time
seat = os.path.basename(sys.argv[0])
args = sys.argv[1:]
if "--version" in args:
    print(seat + " 0.0"); sys.exit(3 if os.environ.get("FAKE_VERSION") == "broken" else 0)
mode = os.environ.get("FAKE_" + seat.upper(), "ok")
stdin = sys.stdin.read() if seat == "codex" else ""
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"seat": seat, "args": args, "cwd": os.getcwd(), "stdin": stdin,
                        "git_dir": os.environ.get("GIT_DIR"), "files": sorted(os.listdir(".")), "tmpdir": os.environ.get("TMPDIR")}) + "\n")
if mode == "hang":
    time.sleep(60)
if mode == "quota":
    print(json.dumps({"type": "turn.failed", "error": {"message": "quota reached"}} if seat == "codex" else
                     {"event": "result", "result": {"status": "ERROR", "response": "", "error": "quota reached"}}))
    sys.exit(3)
if mode == "orphan":
    import subprocess
    child = subprocess.Popen(["sleep", "60"]); open(os.environ["FAKE_LOG"] + ".pid", "w").write(str(child.pid))
    os.makedirs("locked/inner"); os.chmod("locked", 0)
    os.makedirs(os.environ["TMPDIR"] + "/locked/inner"); os.chmod(os.environ["TMPDIR"] + "/locked", 0o500)
if mode in ("build", "buildhang"):
    open("built.txt", "w").write("built\n"); open("bin.dat", "wb").write(bytes(range(256)))
if mode == "buildhang":
    time.sleep(60)
schema = "--output-schema" in args or "--json-schema" in args
finding = {"severity": "major", "confidence": "high", "file": "a.txt", "line": 1, "title": seat + "-finding",
           "detail": "d", "repro": "", "reproduced": False}
answer = {"verdict": "request_changes", "summary": "s", "coverage": "all", "findings": [finding]} if schema else "PLAN by " + seat
if mode == "badtypes": answer["findings"][0].update(severity=[], line="one", reproduced="yes")
if mode == "badjson": answer = {"verdict": "approve"} if schema else ""
text = answer if isinstance(answer, str) else json.dumps(answer)
if seat == "codex":
    if mode != "noturn":
        open(args[args.index("-o") + 1], "w").write(text)
        print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1}}))
        if mode == "turnfailed": print(json.dumps({"type": "turn.failed", "error": {}}))
else:
    print(json.dumps({"event": "init", "init": {"model": "fake-gemini"}}))
    res = {"status": "ERROR" if mode == "noturn" else "SUCCESS", "response": text, "usage": {}}
    if schema and not isinstance(answer, str): res["structured_output"] = answer
    print(json.dumps({"event": "result", "result": res}))
sys.exit(1 if mode == "fail" else 0)
'''


class TrioTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        fakes = self.tmp / "fakes"
        fakes.mkdir()
        for name in ("codex", "agy"):
            (fakes / name).write_text(FAKE)
            (fakes / name).chmod(0o755)
        self.log = self.tmp / "calls.jsonl"
        self.env = {
            "PATH": f"{fakes}:{os.environ['PATH']}", "HOME": str(self.tmp), "FAKE_LOG": str(self.log),
            "XDG_STATE_HOME": str(self.tmp / "state"), "XDG_CACHE_HOME": str(self.tmp / "cache"),
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
        }
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.brief = self.tmp / "brief.md"
        self.brief.write_text("goal: test\n")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "protocol.file.allow=always", *args],
                           cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def commit(self, name: str = "a.txt", text: str = "one\n") -> None:
        (self.repo / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def trio(self, *args: str, cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(TRIO), *args], cwd=cwd or self.repo,
                              env={**self.env, **env}, capture_output=True, text=True, timeout=50)

    def review(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return self.trio("review", "--brief", str(self.brief), *args, cwd=None, **env)

    def calls(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    # --- review ---------------------------------------------------------------
    def test_review_reports_findings_of_both_seats(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        p = self.review()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("codex-finding", p.stdout)
        self.assertIn("agy-finding", p.stdout)
        self.assertIn("+two", self.calls()[0]["stdin"] or self.calls()[1]["stdin"])

    def test_review_leaves_index_worktree_and_worktree_list_untouched(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("staged\n")
        self.git("add", "a.txt")
        (self.repo / "a.txt").write_text("unstaged\n")
        (self.repo / "new.txt").write_text("untracked\n")
        before = (self.git("status", "--porcelain"), self.git("diff", "--cached"), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.review().returncode, 0)
        after = (self.git("status", "--porcelain"), self.git("diff", "--cached"), self.git("rev-parse", "HEAD"))
        self.assertEqual(before, after)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        for call in self.calls():
            self.assertIn("new.txt", call["files"])
            self.assertNotEqual(call["cwd"], str(self.repo))

    def test_guest_leftovers_are_cleaned_up(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        self.assertEqual(self.review("--seats", "codex", FAKE_CODEX="orphan").returncode, 0)
        pid = int((self.tmp / "calls.jsonl.pid").read_text())
        state = Path(f"/proc/{pid}/stat")
        self.assertTrue(not state.exists() or state.read_text().split()[2] == "Z", "child process is still running")
        self.assertEqual(list((self.tmp / "cache/trio/wt").iterdir()), [])

    def test_termination_stops_guests_and_removes_worktrees(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        for sig in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(sig=sig):
                self.log.unlink(missing_ok=True)
                p = subprocess.Popen([sys.executable, str(TRIO), "review", "--brief", str(self.brief)], cwd=self.repo,
                                     env={**self.env, "FAKE_CODEX": "hang", "FAKE_AGY": "hang"},
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                deadline = time.time() + 20
                while len(self.calls()) < 2 and time.time() < deadline:
                    time.sleep(0.05)
                p.send_signal(sig)
                self.assertNotEqual(p.wait(timeout=15), 0)
                self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
                self.assertEqual(list((self.tmp / "cache/trio/wt").iterdir()), [])

    def test_git_variables_of_the_caller_are_ignored(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        other = self.tmp / "other"
        other.mkdir()
        self.git("init", "-q", cwd=other)
        p = self.review(GIT_DIR=str(other / ".git"), GIT_INDEX_FILE=str(other / "idx"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((other / "idx").exists())
        self.assertEqual([c["git_dir"] for c in self.calls()], [None, None])

    def test_edits_hidden_from_git_are_announced(self) -> None:
        self.commit()
        self.commit("local.txt")
        self.git("update-index", "--assume-unchanged", "local.txt")
        (self.repo / "local.txt").write_text("hidden\n")
        (self.repo / "a.txt").write_text("two\n")
        self.assertIn("local.txt", self.review().stderr)

    def test_other_worktrees_stay_registered_even_when_unreachable(self) -> None:
        self.commit()
        other = self.tmp / "usb"
        self.git("worktree", "add", "-q", "--detach", str(other))
        other.rename(self.tmp / "unplugged")
        (self.repo / "a.txt").write_text("two\n")
        self.assertEqual(self.review().returncode, 0)
        listed = self.git("worktree", "list")
        self.assertIn("usb", listed)
        self.assertEqual(len(listed.splitlines()), 2)

    def test_temp_directory_inside_the_repository_is_not_reviewed(self) -> None:
        self.commit()
        (self.repo / "t").mkdir()
        p = self.review(TMPDIR=str(self.repo / "t"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no changes", p.stderr)

    def test_review_works_before_first_commit(self) -> None:
        (self.repo / "a.txt").write_text("one\n")
        p = self.review()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_review_works_from_subdirectory_and_detached_head(self) -> None:
        self.commit()
        self.git("checkout", "-q", "--detach")
        (self.repo / "sub").mkdir()
        (self.repo / "top.txt").write_text("x\n")
        p = self.trio("review", "--brief", str(self.brief), cwd=self.repo / "sub")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("top.txt", self.calls()[0]["files"])

    def test_review_against_branch_uses_merge_base(self) -> None:
        self.commit()
        self.git("checkout", "-qb", "feat")
        self.commit("feat.txt")
        self.git("checkout", "-q", "main")
        self.commit("other.txt")
        self.git("checkout", "-q", "feat")
        self.assertEqual(self.review("--base", "main", "--seats", "codex").returncode, 0)
        self.assertIn("feat.txt", self.calls()[0]["stdin"])
        self.assertNotIn("other.txt", self.calls()[0]["stdin"])

    def test_same_size_edit_right_after_a_commit_is_seen(self) -> None:
        # git trusts a cached file stat unless the file is as new as the index itself.
        self.git("config", "core.trustctime", "false")
        path, stamp = self.repo / "a.txt", (1_700_000_000, 1_700_000_000)
        path.write_text("one\n")
        os.utime(path, stamp)
        self.git("add", "-A")
        self.git("commit", "-qm", "c")
        path.write_text("two\n")
        os.utime(path, stamp)
        os.utime(self.repo / ".git" / "index", stamp)
        p = self.review()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_empty_diff_is_refused(self) -> None:
        self.commit()
        self.assertNotEqual(self.review().returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_author_is_not_a_reviewer(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        self.assertEqual(self.review("--author", "codex").returncode, 0)
        self.assertEqual([c["seat"] for c in self.calls()], ["agy"])
        self.assertNotEqual(self.review("--author", "codex", "--seats", "codex").returncode, 0)

    def test_failed_seats_are_not_reviews(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        for mode in ("fail", "noturn", "badjson", "badtypes", "turnfailed"):
            for seat in ("CODEX", "AGY"):
                with self.subTest(mode=mode, seat=seat):
                    if (mode, seat) == ("turnfailed", "AGY"):
                        continue  # a codex event
                    p = self.review("--fresh", **{f"FAKE_{seat}": mode})
                    self.assertNotEqual(p.returncode, 0)
                    self.assertIn("FAILED", p.stdout, p.stderr)

    def test_timeout_is_a_failure(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        p = self.review("--timeout", "1", "--seats", "codex", FAKE_CODEX="hang")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("timeout", p.stdout, p.stderr)

    def test_rerun_calls_only_the_failed_seat(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        self.assertNotEqual(self.review(FAKE_AGY="fail").returncode, 0)
        self.log.unlink()
        p = self.review()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([c["seat"] for c in self.calls()], ["agy"])
        self.assertIn("codex-finding", p.stdout)

    # --- what may be sent -----------------------------------------------------
    def test_secret_like_files_and_contents_stop_before_sending(self) -> None:
        self.commit()
        cases = {".env": "x", "deploy.pem": "x", "credentials.json": "{}", "conf.txt": "ghp_" + "a" * 36,
                 "k.txt": "-----BEGIN " + "OPENSSH PRIVATE KEY-----"}
        for name, text in cases.items():
            with self.subTest(name=name):
                (self.repo / name).write_text(text)
                p = self.review()
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(name, p.stderr)
                (self.repo / name).unlink()
        self.assertEqual(self.calls(), [])

    def test_secret_in_an_unchanged_file_stops(self) -> None:
        self.commit("old conf.txt", "token = ghp_" + "a" * 36 + "\n")
        (self.repo / "a.txt").write_text("two\n")
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("old conf.txt", p.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.review("--allow-secret", "old conf.txt").returncode, 0)

    def test_secret_in_a_binary_file_stops(self) -> None:
        self.commit()
        (self.repo / "data.bin").write_bytes(b"\0\0-----BEGIN " + b"RSA PRIVATE KEY-----\n")
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("data.bin", p.stderr)

    def test_secrets_removed_by_the_change_stop(self) -> None:
        self.commit(".env", "PASSWORD=hunter2\n")
        (self.repo / ".env").unlink()
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(".env", p.stderr)
        self.git("checkout", "--", ".env")
        self.git("rm", "-q", ".env")
        self.git("commit", "-qm", "gone")
        self.commit("real.txt", "-- a/safe.txt\nghp_" + "a" * 36 + "\n")
        (self.repo / "real.txt").write_text("clean\n")
        p = self.review("--allow-secret", "safe.txt")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("real.txt", p.stderr)
        self.assertEqual(self.calls(), [])

    def test_failure_names_the_reason_the_guest_gave(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        p = self.review(FAKE_CODEX="quota", FAKE_AGY="quota")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(p.stdout.count("FAILED: exit code 3: quota reached"), 2, p.stdout)

    def test_missing_cli_fails_only_its_own_seat(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        (self.tmp / "fakes" / "agy").unlink()
        p = self.review(PATH=f"{self.tmp / 'fakes'}:/usr/bin:/bin")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("codex-finding", p.stdout)
        self.assertIn("FAILED", p.stdout)

    def test_worktrees_are_added_and_removed_one_at_a_time(self) -> None:
        """git drops an empty .git/worktrees on removal, which breaks an add running at that moment."""
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        log, real = self.tmp / "git.log", shutil.which("git")
        wrapper = self.tmp / "fakes" / "git"
        wrapper.write_text(f"""#!/bin/sh
case "$*" in *"worktree add"*|*"worktree remove"*) ;; *) exec {real} "$@" ;; esac
echo start >> {log}; sleep 0.2
{real} "$@"; code=$?
echo end >> {log}; exit $code
""")
        wrapper.chmod(0o755)
        p = self.review()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(log.read_text().split(), ["start", "end"] * 4)

    def test_damaged_record_is_not_a_review(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        self.review("--seats", "codex")
        record = next((self.tmp / "state").rglob("record.json"))
        whole = json.loads(record.read_text())
        no_findings = {**whole, "review": {"verdict": "approve"}}
        no_model = {k: v for k, v in whole.items() if k != "model"}
        for damage in ("{", "{}", "[]", json.dumps(no_findings), json.dumps(no_model)):
            with self.subTest(damage=damage):
                record.write_text(damage)
                p = self.trio("status", "--seats", "codex")
                self.assertEqual((p.returncode, p.stderr), (1, ""))

    def test_own_files_never_land_in_the_work_tree(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        for var in ("XDG_STATE_HOME", "XDG_CACHE_HOME"):
            with self.subTest(var=var):
                p = self.review(**{var: str(self.repo / "own")})
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(var, p.stderr)
                self.assertFalse((self.repo / "own").exists())
        self.assertEqual(self.calls(), [])
        (self.repo / ".gitignore").write_text("own/\n")
        self.assertEqual(self.review(XDG_STATE_HOME=str(self.repo / "own")).returncode, 0)

    def test_secret_in_the_brief_stops(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        self.brief.write_text("use AKIA" + "A" * 16 + "\n")
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("brief", p.stderr)

    def test_ignored_files_and_example_env_are_fine(self) -> None:
        self.commit(".gitignore", ".env\n")
        (self.repo / ".env").write_text("SECRET=1\n")
        (self.repo / ".env.example").write_text("SECRET=\n")
        self.assertEqual(self.review().returncode, 0)
        self.assertNotIn(".env", self.calls()[0]["files"])

    def test_secret_can_be_allowed_by_path(self) -> None:
        self.commit()
        (self.repo / "test.pem").write_text("fixture\n")
        self.assertEqual(self.review("--allow-secret", "test.pem").returncode, 0)

    def test_links_leaving_the_repository_are_removed_from_the_copy(self) -> None:
        self.commit()
        (self.repo / "out").symlink_to(self.tmp / "brief.md")
        (self.repo / "in").symlink_to("a.txt")
        self.assertEqual(self.review().returncode, 0)
        self.assertNotIn("out", self.calls()[0]["files"])
        self.assertIn("in", self.calls()[0]["files"])
        self.assertTrue((self.repo / "out").is_symlink())

    def test_nested_repository_content_is_not_silently_skipped(self) -> None:
        self.commit()
        nested = self.repo / "nested"
        nested.mkdir()
        self.git("init", "-q", cwd=nested)
        (nested / "x").write_text("x")
        self.git("add", "-A", cwd=nested)
        self.git("commit", "-qm", "n", cwd=nested)
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("nested", p.stderr)

    def test_dirty_submodule_stops(self) -> None:
        lib = self.tmp / "lib"
        lib.mkdir()
        self.git("init", "-q", cwd=lib)
        (lib / "x").write_text("x")
        self.git("add", "-A", cwd=lib)
        self.git("commit", "-qm", "n", cwd=lib)
        self.commit()
        self.git("submodule", "--quiet", "add", str(lib), "sub")
        self.git("commit", "-qam", "sub")
        (self.repo / "a.txt").write_text("two\n")
        self.assertEqual(self.review().returncode, 0)
        (self.repo / "sub" / "x").write_text("dirty")
        self.assertNotEqual(self.trio("status").returncode, 0)
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("sub", p.stderr)
        self.git("mv", "sub", "moved")
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("moved", p.stderr)

    def test_updated_submodule_stops_until_named(self) -> None:
        lib = self.tmp / "lib"
        lib.mkdir()
        self.git("init", "-q", cwd=lib)
        (lib / "x").write_text("x")
        self.git("add", "-A", cwd=lib)
        self.git("commit", "-qm", "n", cwd=lib)
        self.commit()
        self.git("submodule", "--quiet", "add", str(lib), "sub")
        self.git("commit", "-qam", "sub")
        (self.repo / "sub" / "x").write_text("newer")
        self.git("commit", "-qam", "newer", cwd=self.repo / "sub")
        p = self.review()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("sub", p.stderr)
        self.assertEqual(self.review("--skip-nested", "sub").returncode, 0)
        self.assertNotEqual(self.trio("status").returncode, 0)
        self.assertEqual(self.trio("status", "--skip-nested", "sub").returncode, 0)

    def test_oversized_diff_stops(self) -> None:
        self.commit()
        (self.repo / "big.txt").write_text("x" * 5000)
        self.assertNotEqual(self.review("--max-bytes", "1000").returncode, 0)
        self.assertEqual(self.calls(), [])

    # --- status ---------------------------------------------------------------
    def test_status_is_bound_to_the_reviewed_tree(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        self.assertNotEqual(self.trio("status").returncode, 0)
        self.review()
        p = self.trio("status")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("codex-finding", p.stdout)
        self.git("add", "-A")  # staging does not change the content
        self.assertEqual(self.trio("status").returncode, 0)
        (self.repo / "a.txt").write_text("three\n")
        self.assertNotEqual(self.trio("status").returncode, 0)

    def test_status_requires_every_requested_seat(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("two\n")
        self.review("--seats", "codex")
        self.assertNotEqual(self.trio("status").returncode, 0)
        self.assertEqual(self.trio("status", "--seats", "codex").returncode, 0)

    # --- ask / build ----------------------------------------------------------
    def test_ask_sends_the_same_brief_to_isolated_seats(self) -> None:
        self.commit()
        p = self.trio("ask", "--brief", str(self.brief))
        self.assertEqual(p.returncode, 0, p.stderr)
        calls = {c["seat"]: c for c in self.calls()}
        self.assertEqual(set(calls), {"codex", "agy"})
        self.assertIn("goal: test", calls["codex"]["stdin"])
        self.assertEqual(calls["codex"]["args"][calls["codex"]["args"].index("-s") + 1], "read-only")
        settings = json.loads(calls["agy"]["args"][calls["agy"]["args"].index("--settings") + 1])
        self.assertIn("write_file(*)", settings["permissions"]["deny"])
        self.assertIn("command(*)", settings["permissions"]["deny"])

    def test_build_returns_an_applicable_patch_without_touching_the_repo(self) -> None:
        self.commit()
        (self.repo / "a.txt").write_text("wip\n")
        p = self.trio("build", "--brief", str(self.brief), FAKE_CODEX="build")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.repo / "built.txt").exists())
        patch = next(x.split(": ", 1)[1] for x in p.stdout.splitlines() if x.startswith("patch: "))
        self.git("apply", patch)
        self.assertEqual((self.repo / "built.txt").read_text(), "built\n")
        self.assertEqual((self.repo / "bin.dat").read_bytes(), bytes(range(256)))
        self.assertEqual((self.repo / "a.txt").read_text(), "wip\n")

    def test_build_can_replace_a_link_that_leaves_the_repository(self) -> None:
        for name in ("built.txt", "bin.dat", "other"):
            (self.repo / name).symlink_to("/etc/hostname")
        self.git("add", "-A")
        self.git("commit", "-qm", "links")
        p = self.trio("build", "--brief", str(self.brief), FAKE_CODEX="build")
        self.assertEqual(p.returncode, 0, p.stderr)
        patch = next(x.split(": ", 1)[1] for x in p.stdout.splitlines() if x.startswith("patch: "))
        self.git("apply", patch)
        self.assertEqual((self.repo / "built.txt").read_text(), "built\n")
        self.assertFalse((self.repo / "built.txt").is_symlink())
        self.assertEqual(os.readlink(self.repo / "other"), "/etc/hostname")

    def test_failed_build_does_not_offer_its_patch_as_complete(self) -> None:
        self.commit()
        p = self.trio("build", "--brief", str(self.brief), "--timeout", "1", FAKE_CODEX="buildhang")
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn("\npatch: ", p.stdout)
        self.assertIn("incomplete patch: ", p.stdout)

    def test_build_without_changes_fails(self) -> None:
        self.commit()
        self.assertNotEqual(self.trio("build", "--brief", str(self.brief)).returncode, 0)

    def test_doctor_reports_missing_cli(self) -> None:
        self.assertEqual(self.trio("doctor").returncode, 0)
        self.assertNotEqual(self.trio("doctor", FAKE_VERSION="broken").returncode, 0)
        (self.tmp / "fakes" / "agy").unlink()
        env_path = f"{self.tmp / 'fakes'}:/usr/bin:/bin"
        self.assertNotEqual(self.trio("doctor", PATH=env_path).returncode, 0)


if __name__ == "__main__":
    unittest.main()
