---
name: conlang-translate
description: 話ごとの台詞（複数文）を導入位置つきで翻訳し、未登録語を意味場に沿って仮登録し、欠落概念や類義語を扱いながら翻訳履歴とPRにまとめるときに使う。
---

## 使いどころ
UC-03（台詞の翻訳と新語の確定）、UC-11（運用AIによる自動翻訳と報告）、UC-17（類義語・関連語の追加）、UC-19（存在しない概念の設定と演出）で使う。

## 前提の読み込み
- `dictionary/<language_id>/language.json` と現行版 `designs/<version>.json`（`semantic_fields`、`absent_fields`、語順・マーカーの確認）
- `dictionary/<language_id>/lexicon.json`（未登録語が既存語族に合うか）と `roots.json`（対応する意味場に語根が既にあるか）
- 既存の欠落一覧: `python -m src.autolang.cli --root dictionary --language <language_id> gaps`

## 手順
1. 台詞（複数文）と導入位置（例: 第12話）を受け取る
2. 既登録語だけで訳せるか確認する（LLM は使わない、NFR-03）:
   `python -m src.autolang.cli --root dictionary --language <language_id> translate "昨日森で狼を見た" --introduced-in 第12話 --dictionary-only`
   `unresolved` が空なら 5 へ進む
3. 未解決語ごとに Claude が語句・グロス・意味場を判断する（docs/design.md 3.1 手順4）。既に `gaps` にある概念、または設計の `absent_fields` に当たる意味場なら欠落として扱い（補完しない）、4 を飛ばして手順6のUC-19対応に回す
4. 新語は意味場に沿って生成する。候補と成立過程を確認してから採用する:
   `python -m src.autolang.cli --root dictionary --language <language_id> propose <見出し語> <gloss...> --field <field> --n 3`
   同じ意味場の既存語（例: 狼vorak）と語根を共有する候補（例: 犬vorik）が出ているか確認し、選んだ候補を仮登録する:
   `python -m src.autolang.cli --root dictionary --language <language_id> propose <見出し語> <gloss...> --field <field> --register --status provisional --introduced-in 第12話`
5. 未解決語をすべて仮登録したら、本翻訳を実行する（辞書に書き込み、翻訳履歴 `translations/<introduced_in>.jsonl` に1件追記される）:
   `python -m src.autolang.cli --root dictionary --language <language_id> translate "昨日森で狼を見た" --introduced-in 第12話`
   要求内で同じ新語が複数文にまたがっても一つに解決される。この呼び出し自体は新規登録を起こさない（4で仮登録済みのため）
6. 欠落概念（UC-19）は方針どおりに処理される。新規に「存在しない」と定義したい語・意味場は
   `python -m src.autolang.cli --root dictionary --language <language_id> set-gap <見出し語> --strategy circumlocution --expression "曲がる;言葉" --note "この民は嘘の概念を持たない" --introduced-in 第12話`
   のように登録してから 2 に戻り訳し直す。`--strategy` は `circumlocution` / `borrow`（`--source-language` 併用）/ `untranslatable` / `forbid`
7. `translate` の戻り値の `gaps`・`added_terms`・警告を確認する

## Claude が担う判断
- 未解決語の意味場分類（作者指定 → Claude の判断 → 組み込み意味場表 → 未分類の順で最終決定）
- 類義語・関連語（UC-17）が既存語族の語根を共有するように、`propose` の候補から適切なものを選ぶ
- 欠落概念かどうかの判定と、迂言表現（circumlocution の `expression`）の日本語選定
- 語源説明文の確認（`propose` の各候補が返す `note`）

## CLI 単体で動かすとき
Skill 実行時は Claude が未解決語の解析を担う。CLI 単体・CI では `translate` 内部の未解決語処理が OpenAI 互換 API（`src/autolang/ai_client.py` の `OpenAICompatibleTextResolver`、`OPENAI_API_KEY` / `DCG_API_BASE` / `DCG_MODEL`）を1回呼び、失敗時はルールベース（字種分割、組み込み意味場表）に切り替わる。`mode_used` で `dictionary`/`llm`/`rule` を判別できる。

## 書き込みとコミット
1. 作業ブランチを切る
2. `python -m src.autolang.cli --root dictionary --language <language_id> lint --allow-provisional` を通す
3. 1 操作 1 コミット。新語の仮登録は `dcg(<language_id>): propose <term> [<introduced_in>]`、欠落登録は `dcg(<language_id>): set-gap <term> [<introduced_in>]`、翻訳の追記は `dcg(<language_id>): translate <introduced_in>`
4. PR を開く。**マージはしない**（確定・却下は作者がPR上で行う。UC-03手順5）

## PR 本文に書くこと
- 追加語: 今回仮登録した見出し語・架空語・意味場の一覧
- 欠落: 遭遇した欠落概念とその方針・演出意図
- 警告: `propose` が付けた語族外との編集距離1の警告など
- 影響件数: 今回の訳文が使う既存語のうち影響を受けるものがあれば `impact <term>` の件数
