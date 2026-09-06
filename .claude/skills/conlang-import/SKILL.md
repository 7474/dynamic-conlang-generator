---
name: conlang-import
description: 作品用語集（地名・種族・称号・挨拶など数十〜数百語）をCSV/JSONから最初に辞書へ一括登録するときに使う。
---

## 使いどころ
UC-02（基本語彙の一括登録）で使う。

## 前提の読み込み
- `dictionary/<language_id>/language.json` と現行版 `designs/<version>.json`（`semantic_fields`、語根の分類接辞）
- `dictionary/<language_id>/roots.json`（同じ意味場の語が語根を共有できるように、既存語根を把握する）
- 投入する CSV/JSON（docs/design.md 2.7 の列: `term, gloss, pos, field, conlang, introduced_in, aliases, passthrough, note`。`gloss` と `aliases` は `;` 区切り）

## 手順
1. 作者が用意した CSV/JSON を読む。作中で既に使っている語は `conlang` 列に語形を指定してもらう（`origin=manual` で登録される）
2. `conlang` 列が空の行は Claude が意味場を判断し、必要なら `field` 列を埋める（未指定でも組み込み意味場表 `semantic_fields[].glosses` で分類されるが、Claude が判断した方が語族が安定する）
3. 生成される語形を事前に見たい行は `propose` で確認してよい（登録はしない、確認のみ）:
   `python -m src.autolang.cli --root dictionary --language <language_id> propose <term> <gloss...> --field <field> --n 3`
4. まず `--dry-run` で試す:
   `python -m src.autolang.cli --root dictionary --language <language_id> import samples/basic_terms.csv --dry-run --status canon`
   行ごとの `results`（`registered`/`skipped`/`error`）を確認し、`error` 行があれば元データを直す
5. 問題なければ本適用する（`--dry-run` を外す）:
   `python -m src.autolang.cli --root dictionary --language <language_id> import samples/basic_terms.csv --status canon`
6. 同じファイルをもう一度投入しても2回目の登録が0件であることを確認する（受け入れ確認）

## Claude が担う判断
- `field` 未指定行の意味場分類
- `conlang` 未指定行が生成する語形の事前確認（語族の語根共有が保たれているか）
- エラー行（語形指定が既存語と同形など）の修正方針

## CLI 単体で動かすとき
`import` 自体は決定的な CLI 処理で、未指定語の生成は `lexicon.py` の登録経路（`EtymologyEngine`）がそのまま使われる。Claude不在（CI・CLI単体）でも `field` を空のまま投入すれば組み込み意味場表で分類されるため動作は保証されるが、語族の一貫性は Claude が `field` を埋めた場合より落ちることがある。

## 書き込みとコミット
1. 作業ブランチを切る
2. `python -m src.autolang.cli --root dictionary --language <language_id> lint --allow-provisional` を通す
3. 1 操作 1 コミット。件名 `dcg(<language_id>): import <ファイル名> [<introduced_in>]`
4. PR を開く。**マージはしない**

## PR 本文に書くこと
- 追加語: `registered` になった行数と代表例
- 欠落: 該当なし（一括登録では通常発生しない）
- 警告: `error`/`skipped` 行の件数と理由
- 影響件数: 既存語を変更していないこと（UC-02 の受け入れ確認: 既存語は変更しない）を明記
