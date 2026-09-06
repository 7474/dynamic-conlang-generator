---
name: conlang-export
description: 単行本の設定資料、読者向け公開辞書、翻訳者向け一覧を作るために、辞書・語族・欠落一覧・文法要点を絞り込んで整えるときに使う。
---

## 使いどころ
UC-09（辞書・設定資料の出力）で使う。

## 前提の読み込み
- `dictionary/<language_id>/language.json` と現行版 `designs/<version>.json`（文法要点の元になる `syntax`・`derivational_suffixes`）
- `dictionary/<language_id>/lexicon.json`（既定は `canon` のみを対象にする）と `roots.json`（語族一覧の元）

## 手順
1. 出力対象を決める。状態は既定 `canon` のみ（`provisional`/`deprecated` を含めたいときのみ `--status` に列挙する）。品詞・導入位置・語族の絞込は列に残して読者側で読む
2. 語彙表を出す。並び順は日本語順（`term`）・架空語順（`conlang`）・語族順（`family`）から選ぶ:
   `python -m src.autolang.cli --root dictionary --language <language_id> export --format csv --columns term,conlang,gloss,pos,aliases,introduced_in,status,etymology --sort term --status canon --out out/<language_id>_lexicon.csv`
   別名は主見出しに畳まれて出力される
3. 語族一覧（語根とその派生語）を出す:
   `python -m src.autolang.cli --root dictionary --language <language_id> families --field <field省略可>`
4. この言語に存在しない概念の一覧を出す:
   `python -m src.autolang.cli --root dictionary --language <language_id> gaps`
   方針（`circumlocution`/`borrow`/`untranslatable`/`forbid`）と演出意図（`note`）が入っていることを確認する
5. 文法の要点（語順・マーカー）を出す:
   `python -m src.autolang.cli --root dictionary --language <language_id> grammar --version <省略可>`
6. Claude が 2〜5 の出力を目的の資料形式（単行本の設定資料／読者向け公開辞書／翻訳者向け一覧）にまとめる。語源列には `etymology_note` 形式（`<語形> ＜ <構成>「<意味>」`）が入っていることを確認する

## Claude が担う判断
- 資料の目的（単行本／読者向け／翻訳者向け）に応じた列・並び順・絞込条件の選定
- 出力を読みやすい資料（Markdown・表）に整形する構成
- 語族一覧・欠落一覧をどう地の文に落とし込むか

## CLI 単体で動かすとき
`export`/`families`/`gaps`/`grammar` はいずれも決定的な読み取り専用処理で、LLM は使わない。CI では `main` への push ごとに `artifacts.yml` がこれらと同等の出力（CSV/TSV・語源ノート・語族一覧・欠落一覧）と辞書サイト（`site`）を自動生成する。このSkillは、その自動生成に加えて作者が任意のタイミングで資料をまとめたいときに使う。

## 書き込みとコミット
- ここで使う CLI コマンドはすべて読み取り専用（`writes: false`）で、辞書は変更しない。出力ファイルを資料として直接リポジトリに含めたい場合のみ、作業ブランチで追加し、`python -m src.autolang.cli --root dictionary --language <language_id> lint --allow-provisional` を通したうえで1コミットにまとめて PR を開く（**マージはしない**）。単に読むだけの一時出力なら、コミット・PR は不要

## PR 本文に書くこと（資料をコミットする場合）
- 追加語: 該当なし（読み取り専用の出力）
- 欠落: 資料に含めた欠落概念の件数
- 警告: 出力元の辞書に `provisional` が残っていないか（既定 `canon` のみのため通常は無い）
- 影響件数: 該当なし
