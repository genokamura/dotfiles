#!/usr/bin/env python3
"""The prompts under claude/ must load, and must not point at files that do not exist.

Run: python3 claude/tests/test_harness.py
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
COMMANDS = sorted(ROOT.glob("commands/*.md"))
SKILLS = sorted(ROOT.glob("skills/*/SKILL.md"))
AGENTS = [p for p in sorted(ROOT.glob("agents/*.md")) if p.name != "README.md"]


def frontmatter(path: Path) -> dict[str, str]:
    m = re.match(r"---\n(.*?)\n---\n", path.read_text(), re.S)
    return {k: v.strip(" \"'") for k, v in re.findall(r"^([\w-]+): *(.+)$", m[1], re.M)} if m else {}


class HarnessTest(unittest.TestCase):
    def test_every_prompt_says_when_to_use_it(self) -> None:
        self.assertTrue(COMMANDS and SKILLS and AGENTS)
        for path in COMMANDS + SKILLS + AGENTS:
            with self.subTest(path=path.relative_to(ROOT)):
                description = frontmatter(path).get("description", "")
                self.assertGreater(len(description), 10)  # also rejects the "|" and ">" of a YAML block
                self.assertLessEqual(len(description), 1024)

    def test_names_match_their_place(self) -> None:
        for path, name in [(p, p.parent.name) for p in SKILLS] + [(p, p.stem) for p in AGENTS]:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertEqual(frontmatter(path).get("name"), name)

    def test_referenced_files_exist(self) -> None:
        for path in sorted(ROOT.rglob("*.md")):
            if path.is_relative_to(ROOT / "skills/synced") or path.is_relative_to(ROOT / "skills/.trash"):
                continue  # not ours
            text = path.read_text()
            targets = [ROOT / t for t in re.findall(r"~/\.claude/((?:skills|commands|agents)/[\w./-]+\.\w+)", text)]
            targets += [path.parent / t for t in re.findall(r"\]\((?!https?:|#)([\w./-]+\.\w+)(?:#[^)]*)?\)", text)]
            if path.parent.parent == ROOT / "skills":
                inside = r"(?<![\w/~.])(?:\$\{CLAUDE_SKILL_DIR\}/)?((?:templates|checklists|references|scripts)/[\w./-]+\.\w+)"
                targets += [path.parent / t for t in re.findall(inside, text)]
            for target in targets:
                with self.subTest(path=path.relative_to(ROOT), target=str(target)):
                    self.assertTrue(target.exists())

    def test_readme_names_real_commands_and_files(self) -> None:
        text = (REPO / "README.md").read_text()
        known = {p.stem for p in COMMANDS} | {p.parent.name for p in SKILLS}
        table = text.split("### コマンド一覧")[1].split("###")[0]
        listed = set(re.findall(r"`/([\w-]+)`", table))
        self.assertEqual(listed - known, set())
        self.assertEqual({p.stem for p in COMMANDS} - listed, set(), "commands missing from the README table")
        for target in re.findall(r"`(claude/[\w./-]+\.\w+)`", text):
            with self.subTest(target=target):
                self.assertTrue((REPO / target).exists())


if __name__ == "__main__":
    unittest.main()
