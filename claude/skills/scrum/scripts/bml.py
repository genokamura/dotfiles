#!/usr/bin/env python3
"""Show the Build-Measure-Learn loops of docs/VALUE.md and what keeps them from closing.

Usage: python3 bml.py [--hook] [--today YYYY-MM-DD] [REPO]
--hook prints only the loops that are due, as the JSON a Claude Code hook shows to the user, and always exits 0.
Exit: 0 = consistent (loops may still be due), 1 = something is missing or contradictory, 2 = no VALUE.md.
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import NamedTuple

ACTIVE = ("実行中", "測定中")
STATES = ("計画", "実行中", "測定中", "判定済み")
VERDICTS = ("続ける", "変える", "やめる")
EVIDENCE = ("観測", "聞いた", "推測")
PRB_STATES = ("取り組み中", "解決", "見送り")
PRB_FIELDS = ("誰が・いつ", "困りごと", "今のしのぎ方", "根拠", "目指す変化")
TO_START = ("課題", "仮説", "学びたいこと", "測り方", "現在値", "続ける条件", "やめる条件",
            "やること", "開始日", "確認日")
TO_JUDGE = ("結果", "判定", "判定日", "学び", "次")


class Item(NamedTuple):
    ident: str
    name: str
    fields: dict[str, str]


Report = Callable[[str, str], None]  # (who, what is wrong)


def parse(path: Path, prefix: str, bad: Report) -> list[Item]:
    """The PREFIX-xxx entries of a file. A value that is only a （placeholder） counts as empty."""
    items: list[Item | None] = []  # None: a heading that is not an entry
    field, fenced = "", False
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            fenced = not fenced
        if fenced:
            continue
        if line.startswith("##"):  # a single # may be a comment in pasted output
            m = re.match(rf"### ({prefix}-\d+)[:：] *(.*)", line)
            if not m and re.match(rf"#+ *{prefix}[-_ ]?(\d|X+\b)", line, re.I):
                bad(f"「{line}」", f"見出しを読めない。「### {prefix}-001: 名前」の形で書く")
            items.append(Item(m[1], m[2], {}) if m else None)
            field = ""
        elif items and (item := items[-1]):
            fields = item.fields
            m = re.match(r"- \*\*(.+?)\*\*[:：] *(.*)", line)
            if m:
                field = m[1]
                if field in fields:
                    bad(item.ident, f"{field}が2回書かれている")
                fields[field] = m[2].strip()
            elif field and line.startswith("  ") and line.strip():
                fields[field] = f"{fields[field]} {line.strip()}".strip()
    entries = [i for i in items if i]
    for entry in entries:
        for k, v in entry.fields.items():
            if re.fullmatch(r"（([^（）]|（[^（）]*）)*）", v):
                entry.fields[k] = ""
    return entries


def day(text: str) -> date | None:
    """The date a value starts with; a note in （） may follow it."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\d)( *（.*）)?", text)
    try:
        return date.fromisoformat(m[1]) if m else None
    except ValueError:
        return None


def check_problem(prb: str, f: Mapping[str, str], started: bool, bad: Report) -> None:
    if f.get("状態") not in PRB_STATES:
        bad(prb, f"状態は {' / '.join(PRB_STATES)} のどれか（いまは「{f.get('状態', '')}」）")
    missing = [k for k in PRB_FIELDS if not f.get(k)]
    if started and missing:
        bad(prb, f"仮説が始まっているのに未記入: {', '.join(missing)}")
    if f.get("根拠") and not f["根拠"].startswith(EVIDENCE):
        bad(prb, f"根拠は {' / '.join(EVIDENCE)} のどれかで始める")


def check_bet(bet: str, f: Mapping[str, str], prb_states: Mapping[str, str], known: set[str], bad: Report) -> None:
    state = f.get("状態", "")
    if state not in STATES:
        bad(bet, f"状態は {' / '.join(STATES)} のどれか（いまは「{state}」）")
        return
    needed = () if state == "計画" else TO_START + (TO_JUDGE if state == "判定済み" else ())
    missing = [k for k in needed if not f.get(k)]
    if missing:
        bad(bet, f"{state}なのに未記入: {', '.join(missing)}")
    if f.get("課題") and f["課題"] not in prb_states:
        bad(bet, f"課題「{f['課題']}」がない。PRB-xxx を1つ書く")
    if state in ACTIVE and prb_states.get(f.get("課題", "")) in ("解決", "見送り"):
        bad(bet, f"{state}なのに、課題 {f['課題']} は「{prb_states[f['課題']]}」")
    early = [k for k in ("結果", "判定", "判定日") if f.get(k)]
    if state != "判定済み" and early:
        bad(bet, f"{', '.join(early)}があるのに状態が「{state}」")
    for k in ("開始日", "確認日", "判定日"):
        if f.get(k) and not day(f[k]):
            bad(bet, f"{k}「{f[k]}」は YYYY-MM-DD で書く")
    start = day(f.get("開始日", ""))
    for k in ("確認日", "判定日"):
        if start and (later := day(f.get(k, ""))) and later < start:
            bad(bet, f"{k}が開始日より前")
    if f.get("判定") and f["判定"] not in VERDICTS:
        bad(bet, f"判定は {' / '.join(VERDICTS)} のどれか")
    nexts = re.findall(r"(?:BET|PRB)-\d+", re.sub(r"（.*?）", "", f.get("次", "")))
    for n in nexts:
        if n not in known:
            bad(bet, f"次の {n} がない")
        if n == bet:
            bad(bet, "次が自分自身を指している")
    if f.get("判定") == "変える" and f.get("次") and not nexts:
        bad(bet, "判定が「変える」なら、次に BET か PRB を書く")


def show_due(start: Path, today: date) -> None:
    """Tell the user which running loops wait for a verdict. Silent if there are none."""
    for folder in (start.resolve(), *start.resolve().parents):
        value = folder / "docs/VALUE.md"
        if value.exists() or (folder / ".git").exists():
            break
    if not value.exists():
        return
    due = []
    for bet, name, f in parse(value, "BET", lambda *_: None):
        check = day(f.get("確認日", ""))
        if f.get("状態") not in ACTIVE or (check and today < check):
            continue
        since = f"確認日 {check} から{(today - check).days}日" if check else "確認日が読めない"
        label = "".join(c for c in name if c.isprintable())
        due.append(f"  {bet} {label}: {since}。/learn {bet}")
    if due:
        print(json.dumps({"systemMessage": "\n".join(["判定待ちの仮説があります（docs/VALUE.md）", *due])}))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", nargs="?", default=".")
    ap.add_argument("--today", type=date.fromisoformat, default=date.today())
    ap.add_argument("--hook", action="store_true")
    args = ap.parse_args()
    if args.hook:
        show_due(Path(args.repo), args.today)
        return 0
    value, backlog = Path(args.repo, "docs/VALUE.md"), Path(args.repo, "docs/PRODUCT_BACKLOG.md")
    if not value.exists():
        print(f"{value} がない。/value で課題と仮説から始める", file=sys.stderr)
        return 2

    problems: list[str] = []
    notes: list[str] = []

    def bad(who: str, text: str) -> None:
        problems.append(f"不備 {who}: {text}")

    prbs, bets = parse(value, "PRB", bad), parse(value, "BET", bad)
    known = {i for i, _, _ in prbs + bets}
    for ident, n in Counter(i for i, _, _ in prbs + bets).items():
        if n > 1:
            bad(ident, "ID が重複")

    prb_states = {i: f.get("状態", "") for i, _, f in prbs}
    started = {f.get("課題") for _, _, f in bets if f.get("状態") in STATES[1:]}
    for prb, _, f in prbs:
        check_problem(prb, f, prb in started, bad)
        kind = f.get("根拠", "")
        if kind.startswith("推測") and f.get("状態") == "取り組み中":
            notes.append(f"注意 {prb}: 根拠が推測だけ。最初の仮説は、課題が本当にあるかを確かめる小さなものにする")

    active: dict[str, list[str]] = defaultdict(list)
    days: list[int] = []
    verdicts: Counter[str] = Counter()
    print("ループ:")
    for bet, name, f in bets:
        check_bet(bet, f, prb_states, known, bad)
        state = f.get("状態", "")
        start, check, end = (day(f.get(k, "")) for k in ("開始日", "確認日", "判定日"))
        line = f"  {bet} {name} [{state}]"
        if state in ACTIVE:
            active[f.get("課題", "")].append(bet)
            if check and args.today >= check:
                line += f" 要判定: 確認日 {check} から {(args.today - check).days}日。/learn {bet}"
            elif check:
                line += f" 確認日 {check} まで {(check - args.today).days}日"
        elif state == "判定済み":
            if f.get("判定") in VERDICTS:
                verdicts[f["判定"]] += 1
                if start and end and end >= start:
                    days.append((end - start).days)
            line += f" {f.get('判定', '')}"
        print(line)
    if not bets:
        print("  なし。/value で仮説を立てる")
    elif not active:
        notes.append("注意: 動いているループがない。/value で次の仮説を始めるか、/learn で判定を次につなぐ")
    for prb, ids in active.items():
        if prb and len(ids) > 1:
            notes.append(f"注意 {prb}: {', '.join(ids)} が同時に動いている。どれが効いたか区別できるか確かめる")
    if verdicts:
        counts = " / ".join(f"{v} {verdicts[v]}" for v in VERDICTS)
        mean = f"、1周 平均 {round(sum(days) / len(days))}日" if days else ""
        print(f"判定 {sum(verdicts.values())}件（{counts}）{mean}")

    bet_ids = {i for i, _, _ in bets}
    for pbi, _, f in parse(backlog, "PBI", bad) if backlog.exists() else ():
        if f.get("状態", "").startswith(("完了", "廃止")):
            continue
        link = f.get("仮説", "")
        refs = re.findall(r"BET-\d+", link)
        if not refs and not re.match(r"土台（.+）", link):
            bad(pbi, "仮説に BET-xxx か「土台（理由）」を書く")
        for r in refs:
            if r not in bet_ids:
                bad(pbi, f"仮説の {r} がない")

    for line in problems + notes:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
