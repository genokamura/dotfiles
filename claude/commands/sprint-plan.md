---
description: スプリントプランニングを実施する（ゴール設定 → PBI 選択 → タスク分解）
---

scrum スキルと eng-core スキルを読み込み、スプリントプランニングを実施して
ください。

引数（任意・ゴール案や期間）: $ARGUMENTS

手順:
1. docs/PRODUCT_BACKLOG.md と直近のスプリントファイルを読む。
   前スプリントが「完了」状態でなければ、先に /sprint-end を促して終了する。
2. docs/VALUE.md があれば bml.py（~/.claude/skills/scrum/bml.md 参照）を実行する。
   「要判定」の仮説は計画を変えうるので、先に /learn をするかを PO に選んでもらう。
3. 前スプリントのベロシティ（初回は仮）からキャパシティ目安を出す。
4. バックログ上位の PBI について Definition of Ready を確認する。
   Ready でないものは、その場で PO と受入基準・見積を詰めて Ready にするか、
   見送るかを決める。
5. PO とスプリントゴール（1文。確かめる仮説か起こす変化）を合意する。
6. ゴールに沿って PBI を選択する（キャパシティ超過なら PO に絞らせる）。
7. templates/SPRINT.md から docs/sprints/SPRINT-NNN.md を生成し、各 PBI を
   eng-core の作業単位（1 red-green-refactor で終わる粒度）のタスクに分解する。
8. バックログ側の選択 PBI の状態を「スプリント中(SPRINT-NNN)」に更新する。
9. 最初に着手するタスクを提示し、実装は /tdd の手順で進めることを確認する。
