#!/usr/bin/env python3
"""Tests for bml.py. Run: python3 claude/skills/scrum/tests/test_bml.py"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
PRB = {"誰が・いつ": "自分", "困りごと": "x", "今のしのぎ方": "手作業", "根拠": "観測 — 3回/週", "目指す変化": "3 → 0", "状態": "取り組み中"}
BET = {"課題": "PRB-001", "仮説": "h", "学びたいこと": "l", "測り方": "`wc -l log`", "現在値": "3", "続ける条件": "1以下",
       "やめる条件": "3以上", "やること": "alias", "開始日": "2026-01-01", "確認日": "2026-01-10", "状態": "実行中"}
DONE = {**BET, "状態": "判定済み", "結果": "0", "判定": "続ける", "判定日": "2026-01-11", "学び": "y", "次": "なし"}


def item(ident: str, fields: dict[str, str]) -> str:
    return f"### {ident}: name\n" + "".join(f"- **{k}**: {v}\n" for k, v in fields.items()) + "\n"


class BmlTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.docs = Path(tmp.name) / "docs"
        self.docs.mkdir()

    def run_bml(self, *items: str, today: str = "2026-01-05", backlog: str | None = None) -> subprocess.CompletedProcess[str]:
        (self.docs / "VALUE.md").write_text("# v\n\n" + "".join(items))
        if backlog is not None:
            (self.docs / "PRODUCT_BACKLOG.md").write_text(backlog)
        return self.call(today)

    def call(self, today: str = "2026-01-05") -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SKILL / "scripts/bml.py"), "--today", today, str(self.docs.parent)],
                              capture_output=True, text=True)

    def hook(self, *items: str, today: str, start: Path | None = None) -> str:
        """The message the session start hook shows; empty if it stays silent."""
        if items:
            (self.docs / "VALUE.md").write_text("# v\n\n" + "".join(items))
        p = subprocess.run([sys.executable, str(SKILL / "scripts/bml.py"), "--hook", "--today", today,
                            str(start or self.docs.parent)], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return str(json.loads(p.stdout)["systemMessage"]) if p.stdout else ""

    def assertProblem(self, p: subprocess.CompletedProcess[str], *words: str) -> None:
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        found = [x for x in p.stdout.splitlines() if x.startswith("不備") and all(w in x for w in words)]
        self.assertTrue(found, p.stdout)

    def test_healthy_loop(self) -> None:
        p = self.run_bml(item("PRB-001", PRB), item("BET-001", BET))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("BET-001", p.stdout)
        self.assertIn("実行中", p.stdout)
        self.assertNotIn("要判定", p.stdout)
        self.assertNotIn("不備", p.stdout)

    def test_missing_file(self) -> None:
        p = self.call()
        self.assertEqual(p.returncode, 2)
        self.assertIn("/value", p.stderr)

    def test_untouched_template_is_a_plan_without_problems(self) -> None:
        p = self.run_bml((SKILL / "templates/VALUE.md").read_text())
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("BET-001", p.stdout)

    def test_the_documented_example_is_valid(self) -> None:
        example = (SKILL / "bml.md").read_text().split("<example>")[1].split("</example>")[0]
        p = self.run_bml(example)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("判定 1件", p.stdout)

    def test_started_bet_needs_its_criteria_first(self) -> None:
        for field in ("課題", "仮説", "やること", "測り方", "現在値", "続ける条件", "やめる条件", "学びたいこと", "開始日", "確認日"):
            for value in ("", "（あとで）"):
                with self.subTest(field=field, value=value):
                    self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", {**BET, field: value})), "BET-001", field)

    def test_due_from_the_check_date_on(self) -> None:
        for state in ("実行中", "測定中"):
            bet = item("PRB-001", PRB) + item("BET-001", {**BET, "状態": state})
            self.assertNotIn("要判定", self.run_bml(bet, today="2026-01-09").stdout)
            p = self.run_bml(bet, today="2026-01-12")
            self.assertIn("要判定", p.stdout)
            self.assertIn("2日", p.stdout)
            self.assertEqual(p.returncode, 0)
            self.assertIn("要判定", self.run_bml(bet, today="2026-01-10").stdout)

    def test_judged_bet_needs_result_and_learning(self) -> None:
        for field in ("結果", "判定", "判定日", "学び", "次"):
            with self.subTest(field=field):
                self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", {**DONE, field: ""})), "BET-001", field)
        self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", {**DONE, "判定": "たぶん続ける"})), "判定")

    def test_change_needs_a_next_bet(self) -> None:
        self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", {**DONE, "判定": "変える", "次": "なし"})), "次")

    def test_bad_values(self) -> None:
        for change in ({"状態": "進行"}, {"確認日": "来週"}, {"確認日": "20260110"}, {"確認日": "2026-02-30"}, {"確認日": "2025-12-01"}, {"課題": "PRB-009"}, {"課題": "たぶん"}):
            with self.subTest(change=change):
                self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", {**BET, **change})), "BET-001")
        self.assertProblem(self.run_bml(item("PRB-001", {**PRB, "根拠": "みんな困っている"}), item("BET-001", BET)), "PRB-001", "根拠")
        self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", {**DONE, "次": "BET-009"})), "BET-009")
        self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", BET), item("BET-001", BET)), "BET-001", "重複")

    def test_problem_must_be_a_problem_with_its_fields(self) -> None:
        self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", BET), item("BET-002", {**BET, "課題": "BET-001"})), "BET-002", "課題")
        self.assertProblem(self.run_bml(item("PRB-001", {**PRB, "状態": "進行"}), item("BET-001", BET)), "PRB-001", "状態")
        for field in ("誰が・いつ", "困りごと", "今のしのぎ方", "根拠", "目指す変化"):
            with self.subTest(field=field):
                prb = item("PRB-001", {**PRB, field: "（あとで）"})
                self.assertProblem(self.run_bml(prb, item("BET-001", BET)), "PRB-001", field)
                self.assertEqual(self.run_bml(prb, item("BET-001", {**BET, "状態": "計画"})).returncode, 0)

    def test_unreadable_headings_are_reported(self) -> None:
        for heading in ("### BET-X: n", "### BET-2", "## BET-002: n", "### bet-002: n", "### BET002: n", "### BET_002: n", "### PRB2: n", "### BET-XXX: n"):
            with self.subTest(heading=heading):
                self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", BET), heading + "\n"), heading)

    def test_section_titles_are_not_items(self) -> None:
        p = self.run_bml("## PRB（課題）\n", item("PRB-001", PRB), "## BET の一覧\n", item("BET-001", BET))
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_contradictions(self) -> None:
        prb = item("PRB-001", PRB)
        for field, value in (("結果", "0"), ("判定", "続ける"), ("判定日", "2026-01-11")):
            with self.subTest(field=field):
                self.assertProblem(self.run_bml(prb, item("BET-001", {**BET, field: value})), "BET-001", field)
        self.assertProblem(self.run_bml(prb, item("BET-001", {**DONE, "判定": "変える", "次": "BET-001"})), "BET-001", "次")
        for state in ("解決", "見送り"):
            closed = item("PRB-001", {**PRB, "状態": state})
            self.assertProblem(self.run_bml(closed, item("BET-001", BET)), "BET-001", state)
            self.assertEqual(self.run_bml(closed, item("BET-001", DONE)).returncode, 0)
        self.assertProblem(self.run_bml(prb, item("BET-001", BET) + "- **続ける条件**: 別の条件\n"), "BET-001", "続ける条件")

    def test_one_mistake_gives_one_problem(self) -> None:
        draft = item("PRB-001", {**PRB, "困りごと": ""})
        p = self.run_bml(draft, item("BET-001", {**BET, "状態": "進行"}))
        self.assertNotIn("不備 PRB-001", p.stdout)
        unlinked = {**BET, "課題": ""}
        self.assertNotIn("同時に", self.run_bml(item("PRB-001", PRB), item("BET-001", unlinked), item("BET-002", unlinked)).stdout)

    def test_postponed_date_keeps_its_reason(self) -> None:
        p = self.run_bml(item("PRB-001", PRB), item("BET-001", {**BET, "確認日": "2026-01-20（2026-01-10 から延期: 出張）"}), today="2026-01-12")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("まで 8日", p.stdout)

    def test_nested_placeholder_is_empty(self) -> None:
        self.assertProblem(self.run_bml(item("PRB-001", PRB), item("BET-001", {**BET, "現在値": "（測れないなら（なし）と書く）"})), "現在値")
        self.assertEqual(self.run_bml(item("PRB-001", PRB), item("BET-001", {**BET, "現在値": "（平日）3回（休日）1回"})).returncode, 0)

    def test_full_width_colons_are_read(self) -> None:
        text = (item("PRB-001", PRB) + item("BET-001", BET)).replace(": ", "：")
        p = self.run_bml(text)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("実行中", p.stdout)

    def test_guess_is_a_note_not_a_problem(self) -> None:
        p = self.run_bml(item("PRB-001", {**PRB, "根拠": "推測 — たぶん"}), item("BET-001", BET))
        self.assertEqual(p.returncode, 0)
        self.assertIn("推測", p.stdout)

    def test_parallel_bets_on_one_problem_are_noted(self) -> None:
        p = self.run_bml(item("PRB-001", PRB), item("BET-001", BET), item("BET-002", BET))
        self.assertEqual(p.returncode, 0)
        self.assertIn("BET-001, BET-002", p.stdout)

    def test_loop_time_and_verdicts(self) -> None:
        p = self.run_bml(item("PRB-001", PRB), item("BET-001", DONE), item("BET-002", {**DONE, "判定": "やめる", "判定日": "2026-01-21"}))
        self.assertIn("判定 2件", p.stdout)
        self.assertIn("平均 15日", p.stdout)
        self.assertIn("やめる 1", p.stdout)

    def test_counts_agree_when_a_date_is_missing(self) -> None:
        p = self.run_bml(item("PRB-001", PRB), item("BET-001", DONE), item("BET-002", {**DONE, "判定日": ""}))
        self.assertIn("判定 2件（続ける 2", p.stdout)

    def test_summary_counts_only_valid_judgements(self) -> None:
        p = self.run_bml(item("PRB-001", PRB), item("BET-001", {**DONE, "判定": "たぶん"}), item("BET-002", {**DONE, "判定日": "2025-12-01"}))
        self.assertIn("判定 1件（続ける 1", p.stdout)
        self.assertNotIn("平均", p.stdout)

    def test_pasted_output_does_not_end_an_item(self) -> None:
        for paste in ("\n  ```bash\n  # count\n  wc -l log\n  ```", "wc -l\n# 3 lines"):
            with self.subTest(paste=paste):
                p = self.run_bml(item("PRB-001", PRB), item("BET-001", {**BET, "測り方": paste}))
                self.assertEqual(p.returncode, 0, p.stdout)

    def test_ids_in_a_note_are_not_the_next_step(self) -> None:
        for following in ("BET-002（BET-001 の続き）", "なし（BET-099 は却下）"):
            with self.subTest(following=following):
                p = self.run_bml(item("PRB-001", PRB), item("BET-001", {**DONE, "次": following}), item("BET-002", BET))
                self.assertEqual(p.returncode, 0, p.stdout)

    def test_unreadable_backlog_heading_is_reported(self) -> None:
        p = self.run_bml(item("PRB-001", PRB), item("BET-001", BET), backlog="### PBI-XXX: n\n")
        self.assertProblem(p, "PBI-XXX")

    def test_backlog_items_point_to_a_bet(self) -> None:
        value = item("PRB-001", PRB) + item("BET-001", BET)
        ok = item("PBI-001", {"仮説": "BET-001", "状態": "Ready"}) + item("PBI-002", {"仮説": "土台（CI がない）", "状態": "未着手"})
        self.assertEqual(self.run_bml(value, backlog=ok).returncode, 0)
        old = item("PBI-003", {"状態": "完了(SPRINT-001)"}) + item("PBI-004", {"状態": "廃止"})
        self.assertEqual(self.run_bml(value, backlog=old).returncode, 0)
        for bad in ({"状態": "Ready"}, {"仮説": "BET-007", "状態": "Ready"}, {"仮説": "土台", "状態": "Ready"}, {"仮説": "便利そう", "状態": "Ready"}):
            with self.subTest(bad=bad):
                self.assertProblem(self.run_bml(value, backlog=item("PBI-001", bad)), "PBI-001")

    def test_values_may_wrap_and_code_blocks_are_ignored(self) -> None:
        bet = item("BET-001", {**BET, "測り方": "\n  `wc -l log` を実行"})
        fenced = "```\n" + item("BET-099", {"状態": "変"}) + "```\n"
        p = self.run_bml(item("PRB-001", PRB), bet, fenced)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertNotIn("BET-099", p.stdout)

    # --- session start hook ------------------------------------------------------

    def test_hook_names_only_the_loops_that_are_due(self) -> None:
        text = self.hook(item("PRB-001", PRB), item("BET-001", BET), item("BET-002", {**BET, "確認日": "2026-01-20"}),
                         item("BET-003", DONE), item("BET-004", {**BET, "状態": "計画"}), today="2026-01-12")
        self.assertIn("BET-001 name: 確認日 2026-01-10 から2日", text)
        self.assertIn("/learn BET-001", text)
        for other in ("BET-002", "BET-003", "BET-004"):
            self.assertNotIn(other, text)

    def test_hook_speaks_on_the_day_itself(self) -> None:
        bet = item("BET-001", BET)
        self.assertEqual(self.hook(bet, today="2026-01-09"), "")
        self.assertIn("BET-001", self.hook(bet, today="2026-01-10"))

    def test_hook_reports_a_running_loop_that_could_never_become_due(self) -> None:
        for check in ("", "来週"):
            with self.subTest(check=check):
                self.assertIn("確認日が読めない", self.hook(item("BET-001", {**BET, "確認日": check}), today="2026-01-05"))

    def test_hook_is_silent_without_a_value_file(self) -> None:
        self.assertEqual(self.hook(today="2026-01-12"), "")

    def test_hook_works_from_a_subfolder_but_stays_inside_the_repository(self) -> None:
        inner = self.docs.parent / "src/deep"
        inner.mkdir(parents=True)
        self.assertIn("BET-001", self.hook(item("BET-001", BET), today="2026-01-12", start=inner))
        (inner / ".git").mkdir()
        self.assertEqual(self.hook(today="2026-01-12", start=inner), "")

    def test_hook_strips_control_characters(self) -> None:
        text = self.hook(item("BET-001", BET).replace("name", "a\x1b[2Jb"), today="2026-01-12")
        self.assertIn("BET-001 a[2Jb:", text)


if __name__ == "__main__":
    unittest.main()
