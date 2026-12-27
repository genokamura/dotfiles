# ゲスト向けプロンプトの根拠

`scripts/trio.py` の `ROLE` / `TASK` / `CODEX_RULES` / `GEMINI_RULES` / `build_prompt` を変えるとき、
またはモデルを変えるときに読む。記憶ではなく、下の公式ガイドの現物を開いて確かめる。

| 席 | 公式ガイド | 状況 |
|---|---|---|
| codex | https://developers.openai.com/api/docs/guides/latest-model と、[Codex 同梱の写し](https://github.com/openai/codex/blob/main/codex-rs/skills/src/assets/samples/openai-docs/references/prompting-guide.md) | Luna 専用の節はない。GPT-6 ファミリー共通の出発点として書かれ、観察元は Astra |
| gemini | https://aistudio.google.com/docs/prompting-strategies | Helium 専用の節はない。Gemini 共通の節に従う |
| host と Claude のサブエージェント | https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices （モデル別ページへのリンクあり） | モデル別ページは、そこに書かれた症状が出たときだけ適用する |

## ガイドと実装の対応

| ガイドの内容 | 実装 |
|---|---|
| GPT-6: 途中で質問して止まりやすい。範囲と自走の度合いを明示する | `CODEX_RULES` の "Work without asking questions" |
| GPT-6: AGENTS.md やスキルの指示に敏感。優先順位を明示する | `CODEX_RULES` の "takes precedence over" と、`--ignore-user-config` |
| GPT-6: テストをしすぎる。必要な検証の量を示す | "Run only the checks that this task needs" |
| Gemini: 制約・役割・出力形式は先頭に置く | `<role>` `<constraints>` が先頭 |
| Gemini: 長い資料を先、指示を最後に置き、つなぎの句を入れる | `<brief>` `<diff>` の後に "Based on the information above" |
| Gemini: 区切りの形式は1種類に統一する | XML タグだけを使う |
| Gemini: 例を入れる | `<example_finding>` |
| Gemini: 思考モデルに手順の書き出しを求めない | 推論過程の出力を求めない。`temperature` も指定しない |
| Claude: レビューは全件報告させ、下流で絞る | 全席共通で "Report every problem"。絞り込みはホストの裁定で行う |

## 変えるときの確かめ方

1. ガイドの該当箇所を開き、上の表を直す。
2. 既知のバグを含む差分で、変更前後の `trio review --fresh` を比べる。
   見るのは、既知のバグを拾ったか、棄却になる指摘の数、`FAILED` の有無。
3. `python3 claude/skills/trio/tests/test_trio.py` を通す。
