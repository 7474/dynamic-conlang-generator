---
name: conlang-design
description: 作品設定から言語の骨格（音韻・語順・意味場ごとの音象徴・命名パターン・摩耗規則）を起案して確定する、または既存言語の設計を改訂するときに使う。プレビューで雰囲気を確認してから設計を適用する。
---

## 使いどころ
UC-01（言語の起案と設計の確定）、UC-06（設計の改訂）で使う。新規言語を作るときと、既存言語の音韻・語順・意味場配分・命名パターンなどを途中で変えるときの両方に対応する。既存エントリの架空語は設計を適用しても変わらない（docs/design.md 2.5, UC-06 受け入れ確認）。

## 前提の読み込み
- 既存言語の改訂: `dictionary/<language_id>/language.json` で `current_design_version` を確認し、対応する `dictionary/<language_id>/designs/<current_design_version>.json` を読む
- 新規言語: 読み込む設計ファイルは無い（未指定なら組み込み既定値が版 1 になる）
- どちらも `dictionary/<language_id>/roots.json` と `lexicon.json` に目を通し、意味場ごとに既にどんな語根・音の傾向があるかを把握する（改訂時に既存語と衝突しない設計にするため）

## 手順
1. 作者から聞き取る: ジャンル・トーン・参考にしたい言語・使いたい音／避けたい音・既にある固有名詞（docs/design.md 2.1、FR-06）
2. Claude が設計案を docs/design.md 2.5 の形式（JSON）で作る。意味場ごとの音象徴（`sound_symbolism`、例: 神聖語は開母音と流音、軍事語は破裂音）、命名パターン（`name_patterns`）、摩耗規則（`wear_rules`）、意味場の分類接辞（`semantic_fields[].affixes`）などを埋める。この文化に無さそうな概念の候補も別途メモとして出す（`absent_fields` へは自動で入れない。作者の採否を待つ）
3. 案を一時ファイルに書き、プレビューで雰囲気を確認する（設計は保存されない）:
   `python -m src.autolang.cli --root dictionary --language <language_id> preview --design /tmp/draft_design.json --gloss "wolf;dragon;knight" --n 3`
4. `samples` を確認する。既存固有名詞（`reserved_forms`）と同形が出ていないか、望む音節構造・雰囲気になっているかを見る。気に入らなければ 2 に戻って改訂する
5. 採用したら適用する
   - 新規言語: `python -m src.autolang.cli --root dictionary create-language --id <language_id> --name <name> --design /tmp/draft_design.json`（版 1 になる）
   - 既存言語の改訂: `python -m src.autolang.cli --root dictionary --language <language_id> apply-design /tmp/draft_design.json`（版が進む。既存エントリ・語根は再生成しない）
6. 現行設計と版・文法要点を確認する: `python -m src.autolang.cli --root dictionary --language <language_id> design`
7. 欠落候補を作者が採用した場合は、意味場全体なら設計 JSON に `absent_fields` を足して 5 をやり直す。個別語なら `conlang-translate` / `conlang-review` の `set-gap` 手順に委ねる（docs/design.md 3.10）

## Claude が担う判断
- 意味場ごとの音象徴・命名パターン・摩耗の強さの割当
- モデル言語（参考にする実在言語の傾向）の選定
- この文化に無さそうな概念の候補提示（採否は作者。自動では登録しない）

## CLI 単体で動かすとき
Skill 実行時は Claude が設計案そのものを 2.5 の形式で書く。CLI 単体・CI では `src/autolang/design_support.py` の `ConlangDesignSupport.propose_initial_design` / `revise_design` が `src/autolang/ai_client.py` の OpenAI 互換経路（`OPENAI_API_KEY` または `DCG_API_KEY_ENV` が指す変数、`DCG_API_BASE`、`DCG_MODEL`。許可リストは `DCG_ALLOWED_API_BASES` / `DCG_ALLOWED_API_KEY_ENVS`）を1回呼ぶ。キー未設定・呼び出し失敗時はルールベースの fallback 設計に切り替わる（結果の `mode_used` で `ai`/`fallback` を判別できる）。

## 書き込みとコミット
1. 作業ブランチを切る
2. `python -m src.autolang.cli --root dictionary --language <language_id> lint --allow-provisional` を通す
3. 1 操作 1 コミット。件名は新規言語なら `dcg(<language_id>): create-language`、改訂なら `dcg(<language_id>): apply-design`
4. PR を開く。**マージはしない**

## PR 本文に書くこと
- 追加語: 通常 0 件（設計適用は既存エントリを変えないことを明記）
- 欠落: 提案したが `absent_fields` に採用しなかった候補も参考として書く
- 警告: プレビューで見つかった `reserved_forms` との衝突、`lint` の警告
- 影響件数: 設計版が進んだことで以後の新語生成に影響する旨（既存語・翻訳履歴は不変であること）
