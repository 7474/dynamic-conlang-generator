---
name: conlang-name
description: 「灰の森にある村」「竜を討った騎士の家」のような日本語の由来説明から、成立過程の残る固有名詞（地名・人名・家名・称号）を作って登録するときに使う。
---

## 使いどころ
UC-16（地名・人名の命名）で使う。UC-08（固有名詞と透過語の扱い）で命名により固有名詞を作る場合もここを使う。

## 前提の読み込み
- `dictionary/<language_id>/language.json` と現行版 `designs/<version>.json`（`name_patterns`、`derivational_suffixes`、`wear_rules.levels.proper`）
- `dictionary/<language_id>/lexicon.json`（構成語が既に登録済みか確認する）

## 手順
1. 作者から由来（日本語の説明）と種別（地名 `place` / 人名 `person` / 家名 `family` / 称号 `title`）を受け取る。由来案そのものを Claude に出させてもよい
2. Claude が由来を構成語に分解する（例:「灰の森にある村」→ 灰・森・村）
3. 構成語を辞書で検索し、未登録なら先に補完する:
   `python -m src.autolang.cli --root dictionary --language <language_id> search <構成語>`
   見つからなければ意味場を判断して仮登録する:
   `python -m src.autolang.cli --root dictionary --language <language_id> propose <構成語> <gloss> --field <field> --register --status provisional --introduced-in <introduced_in>`
   構成語が欠落概念に当たる場合は登録せずエラーとし、迂言の語で組み立て直す（`gaps` を確認する）
4. 種別のパターンで候補を作る（`--pattern` を省略すると設計の `name_patterns[kind][0]` が使われる）:
   `python -m src.autolang.cli --root dictionary --language <language_id> coin-name place --origin "灰の森にある村" --parts "灰;森;村" --pattern descriptive --n 3`
   人名なら `person`（`meaning`/`patronymic`）、家名なら `family`（`clan`/`occupation`）、称号なら `title`（`role_honorific`）
5. 候補ごとの摩耗前後の形と成立過程（`candidates[].etymology.steps`）を確認する。必要なら単独で摩耗の程度を試す:
   `python -m src.autolang.cli --root dictionary --language <language_id> wear <form> --kind proper --level 2`
6. 候補から選び、品詞 `proper` で確定登録する:
   `python -m src.autolang.cli --root dictionary --language <language_id> coin-name place --origin "灰の森にある村" --parts "灰;森;村" --pattern descriptive --register --term <見出し語> --introduced-in <introduced_in>`
7. 必要なら派生形（`clan`/`trait`/`people`/`child`）も同時に確認する（`derivational_suffixes` を使う `propose`/`coin-name` の追加呼び出し）

## Claude が担う判断
- 由来説明からの構成語抽出（灰・森・村 のような内容語の切り出し）
- 種別に応じたパターン選択（記述複合・所有・出来事・意味名・父称・氏族・敬称）
- 未登録構成語の意味場判断
- 語源説明文（「Vrasnor ＜ vrax-kenor『竜の騎士』」形式）の確認

## CLI 単体で動かすとき
Skill 実行時は Claude が由来から構成語を抽出する。CLI 単体・CI ではルール解析（内容語の字種分割）で構成語を取る。どちらの経路でも `coin-name` の組み立てと摩耗は決定的で、同じ由来・同じ辞書状態なら候補列が再現する（NFR-02）。

## 書き込みとコミット
1. 作業ブランチを切る
2. `python -m src.autolang.cli --root dictionary --language <language_id> lint --allow-provisional` を通す
3. 1 操作 1 コミット。構成語の補完は `dcg(<language_id>): propose <term> [<introduced_in>]`、固有名詞の確定は `dcg(<language_id>): coin-name <term> [<introduced_in>]`
4. PR を開く。**マージはしない**

## PR 本文に書くこと
- 追加語: 補完した構成語と、確定した固有名詞（架空語・語源）
- 欠落: 構成語が欠落概念だった場合はその旨と迂言案
- 警告: 語族外の既存語との編集距離1の警告
- 影響件数: 通常0件（新規固有名詞のため既存語への影響なし）
