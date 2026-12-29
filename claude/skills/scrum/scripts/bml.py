#!/usr/bin/env python3
"""Show the Build-Measure-Learn loops of docs/VALUE.md and what keeps them from closing.

Usage: python3 bml.py [--today YYYY-MM-DD] [REPO]
Exit: 0 = consistent (loops may still be due), 1 = something is missing or contradictory, 2 = no VALUE.md.
"""
import argparse
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ACTIVE = ("実行中", "測定中")
STATES = ("計画", "実行中", "測定中", "判定済み")
VERDICTS = ("続ける", "変える", "やめる")
EVIDENCE = ("観測", "聞いた", "推測")
PRB_STATES = ("取り組み中", "解決", "見送り")
PRB_FIELDS = ("誰が・いつ", "困りごと", "今のしのぎ方", "根拠", "目指す変化")
TO_START = ("課題", "仮説", "学びたいこと", "測り方", "現在値", "続ける条件", "やめる条件", "やること", "開始日", "確認日")
TO_JUDGE = ("結果", "判定", "判定日", "学び", "次")


def parse(path, prefix, bad=None):
    """[(id, name, {field: value})]. A value that is only a （placeholder） counts as empty."""
    items, field, fenced = [], None, False
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            fenced = not fenced
        if fenced:
            continue
        if line.startswith("##"):  # a single # may be a comment in pasted output
            m = re.match(rf"### ({prefix}-\d+)[:：] *(.*)", line)
            if not m and bad and re.match(rf"#+ *{prefix}[-_ ]?(\d|X+\b)", line, re.I):
                bad(f"「{line}」", f"見出しを読めない。「### {prefix}-001: 名前」の形で書く")
            items.append((m[1], m[2], {}) if m else None)
            field = None
        elif items and items[-1]:
            fields = items[-1][2]
            m = re.match(r"- \*\*(.+?)\*\*[:：] *(.*)", line)
            if m:
                field = m[1]
                if bad and field in fields:
                    bad(items[-1][0], f"{field}が2回書かれている")
                fields[field] = m[2].strip()
            elif field and line.startswith("  ") and line.strip():
                fields[field] = f"{fields[field]} {line.strip()}".strip()
    items = [i for i in items if i]
    for _, _, fields in items:
        for k, v in fields.items():
            if re.fullmatch(r"（([^（）]|（[^（）]*）)*）", v):
                fields[k] = ""
    return items


def day(text):
    """The date a value starts with; a note in （） may follow it."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\d)( *（.*）)?", text)
    try:
        return date.fromisoformat(m[1]) if m else None
    except ValueError:
        return None


def check_problem(prb, f, started, bad):
    if f.get("状態") not in PRB_STATES:
        bad(prb, f"状態は {' / '.join(PRB_STATES)} のどれか（いまは「{f.get('状態', '')}」）")
    missing = [k for k in PRB_FIELDS if not f.get(k)]
    if started and missing:
        bad(prb, f"仮説が始まっているのに未記入: {', '.join(missing)}")
    if f.get("根拠") and not f["根拠"].startswith(EVIDENCE):
        bad(prb, f"根拠は {' / '.join(EVIDENCE)} のどれかで始める")


def check_bet(bet, f, prb_states, known, bad):
    state = f.get("状態", "")
    if state not in STATES:
        return bad(bet, f"状態は {' / '.join(STATES)} のどれか（いまは「{state}」）")
    needed = () if state == "計画" else TO_START + (TO_JUDGE if state == "判定済み" else ())
    missing = [k for k in needed if not f.get(k)]
    if missing:
        bad(bet, f"{state}なのに未記入: {', '.join(missing)}")
    if f.get("課題") and f["課題"] not in prb_states:
        bad(bet, f"課題「{f['課題']}」がない。PRB-xxx を1つ書く")
    if state in ACTIVE and prb_states.get(f.get("課題")) in ("解決", "見送り"):
        bad(bet, f"{state}なのに、課題 {f['課題']} は「{prb_states[f['課題']]}」")
    early = [k for k in ("結果", "判定", "判定日") if f.get(k)]
    if state != "判定済み" and early:
        bad(bet, f"{', '.join(early)}があるのに状態が「{state}」")
    for k in ("開始日", "確認日", "判定日"):
        if f.get(k) and not day(f[k]):
            bad(bet, f"{k}「{f[k]}」は YYYY-MM-DD で書く")
    start = day(f.get("開始日", ""))
    for k in ("確認日", "判定日"):
        if start and day(f.get(k, "")) and day(f[k]) < start:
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", nargs="?", default=".")
    ap.add_argument("--today", type=date.fromisoformat, default=date.today())
    args = ap.parse_args()
    value, backlog = Path(args.repo, "docs/VALUE.md"), Path(args.repo, "docs/PRODUCT_BACKLOG.md")
    if not value.exists():
        print(f"{value} がない。/value で課題と仮説から始める", file=sys.stderr)
        return 2

    problems, notes = [], []
    bad = lambda who, text: problems.append(f"不備 {who}: {text}")
    prbs, bets = parse(value, "PRB", bad), parse(value, "BET", bad)
    known = {i for i, _, _ in prbs + bets}
    for ident, n in Counter(i for i, _, _ in prbs + bets).items():
        if n > 1:
            bad(ident, "ID が重複")

    prb_states = {i: f.get("状態") for i, _, f in prbs}
    started = {f.get("課題") for _, _, f in bets if f.get("状態") in STATES[1:]}
    for prb, _, f in prbs:
        check_problem(prb, f, prb in started, bad)
        kind = f.get("根拠", "")
        if kind.startswith("推測") and f.get("状態") == "取り組み中":
            notes.append(f"注意 {prb}: 根拠が推測だけ。最初の仮説は、課題が本当にあるかを確かめる小さなものにする")

    active, days, verdicts = defaultdict(list), [], Counter()
    print("ループ:")
    for bet, name, f in bets:
        check_bet(bet, f, prb_states, known, bad)
        state, start, check, end = f.get("状態", ""), *(day(f.get(k, "")) for k in ("開始日", "確認日", "判定日"))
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
