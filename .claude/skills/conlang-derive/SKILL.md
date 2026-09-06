---
name: conlang-derive
description: 隣国語・古語・方言を主言語から系統的に派生させて子言語を作る、または子言語に借用語を加えるときに使う。
---

## 使いどころ
UC-07（派生言語の追加）、UC-18（借用語の追加）で使う。

## 前提の読み込み
- 親言語の `dictionary/<parent_id>/language.json` と現行版 `designs/<version>.json`（`phonology_replacements`、`syllable`、`phoneme_constraints`）
- 子言語を作る場合は子の親側 `canon` 語彙（`dictionary/<parent_id>/lexicon.json`）の傾向を把握する
- 既存の子言語に継承・借用を行う場合は `dictionary/<child_id>/language.json`（`derivation`）と `lexicon.json`

## 手順
1. 親言語を指定し、派生規則（音韻対応 `phonology_map`、接辞の置換 `suffix_map`）を決める。Claude が提案してもよいし、CLI にプレビューさせてもよい:
   `python -m src.autolang.cli --root dictionary propose-derivation --parent <parent_id>`
   出力の `derivation` を確認・調整する（`mode_used` で `ai`/`fallback` を判別できる）
2. 子言語を作る（派生規則と、必要なら初期継承を同時に行う）:
   `python -m src.autolang.cli --root dictionary derive-language --id <child_id> --name <name> --parent <parent_id> --phonology "v:w;k:kh" --suffix "in:en" --inherit`
   `created`・`derivation`・`inherited`（初期に写像された語数）を確認する
3. 個々の親語がどう写像されるかを事前に見たいときは:
   `python -m src.autolang.cli --root dictionary --language <child_id> map <親の架空語形>`
   `mapped`（子での写像形）と `parent_language_id` が返る
4. 親に後から追加された `canon` 語を子へ反映する（自動反映されないため明示操作。docs/design.md 3.7-5）。まず `--dry-run` で件数を確認する:
   `python -m src.autolang.cli --root dictionary --language <child_id> inherit --introduced-in <introduced_in> --dry-run`
   問題なければ適用する:
   `python -m src.autolang.cli --root dictionary --language <child_id> inherit --introduced-in <introduced_in>`
   子に無い親の `canon` 語だけが `provisional`・`inherited` で追加される。子で既に登録済みの語は上書きされない
5. 借用語を加える（UC-18）。借用元言語と語を指定し、まず登録せずに確認する:
   `python -m src.autolang.cli --root dictionary --language <child_id> borrow <借用元の語形> --from <source_language_id>`
   `steps`（`loan` の適応過程）を確認し、問題なければ登録する:
   `python -m src.autolang.cli --root dictionary --language <child_id> borrow <借用元の語形> --from <source_language_id> --term <見出し語> --register --introduced-in <introduced_in>`
   `origin=loan` で `provisional` 登録される

## Claude が担う判断
- 派生規則（音韻対応・接辞置換）が親言語の音韻からどれだけ変化した「隣国語・古語」らしさになるかの調整
- 借用する語・借用元言語の選定（宗教用語・料理名など、由来として妥当か）
- 継承の再実行が必要なタイミングの判断（親の更新後、子の翻訳前など）

## CLI 単体で動かすとき
Skill 実行時は Claude が派生規則を作ってもよい。CLI 単体・CI では `propose-derivation` が `design_support.py` 経由で OpenAI 互換 API を1回呼び、失敗時は親の `phonology_replacements` を逆向きにする・有声/無声を交替させるなどのルールベース fallback に切り替わる。`inherit` と `borrow` の写像・適応処理自体は常に決定的（NFR-02）。

## 書き込みとコミット
1. 作業ブランチを切る
2. `python -m src.autolang.cli --root dictionary --language <child_id> lint --allow-provisional` を通す
3. 1 操作 1 コミット。子言語作成は `dcg(<child_id>): derive-language`、継承の再実行は `dcg(<child_id>): inherit [<introduced_in>]`、借用語は `dcg(<child_id>): borrow <term> [<introduced_in>]`
4. PR を開く。**マージはしない**

## PR 本文に書くこと
- 追加語: 継承で写像された語数、借用で登録した語
- 欠落: 親の欠落概念のうち子にも継承されたもの（子で上書きした場合はその旨）
- 警告: 借用の音韻適応で禁則音を置換した箇所、語族外との編集距離1の警告
- 影響件数: 継承・借用とも既存の子の語は上書きしないことを明記
