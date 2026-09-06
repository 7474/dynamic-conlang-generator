# samples/

品質基準（`docs/requirements.md` 3章）とユースケーステスト（`docs/use_cases.md`）が使う入力データ一式。
`dictionary/` 本体はここには含めない。テストは一時ディレクトリに辞書を構築し、ここのデータを読み込ませて使う。

## ファイル

- `design.json`
  言語設計のサンプル（`docs/design.md` 2.5 の形）。`normalize_design` を通る。
  `semantic_fields`（獣・自然・神聖・戦・人・言葉の6場）、`sound_symbolism`、`wear_rules`、
  `name_patterns`、`absent_fields`（意味場単位の欠落）、`gap_marker` を含む。

- `basic_terms.csv`
  基本語彙 48 行。列は `import` の契約どおり
  `term,gloss,pos,field,conlang,introduced_in,aliases,passthrough,note`。
  同じ意味場（`field`）に複数語をまとめて並べ、語根共有（FR-11・UC-17）が働くようにしてある。
  `conlang` 列を埋めた行は語形指定（`manual`）、`passthrough` 列を立てた行（`Aren`/`Kael`/`42`）は透過語。
  `lines.txt` の語彙を十分にカバーする。

- `lines.txt`
  物語のセリフ・地の文 38 文（1 行 1 文）。`RuleBasedTextResolver`
  （漢字・カタカナ・ラテン文字の連続を内容語とする）で内容語を取り出せる。
  過去・否定・疑問・複数の各マーカー、透過語（数字・ラテン文字の人名）、
  欠落概念（嘘・海・茶・呪い）を含む文をそれぞれ複数含む。

- `gaps.json`
  存在しない概念の設定例（FR-12・UC-19）。`set-gap` への入力を想定した
  `{term, strategy, expression, source_language, note}` の配列。
  迂言（`circumlocution`＝嘘）・空所（`untranslatable`＝海）・借用（`borrow`＝茶）・
  禁止（`forbid`＝呪い）を1件ずつ含む。

- `names.json`
  固有名詞の命名入力例（FR-11・UC-16）。`{kind, origin, parts, pattern}` の配列。
  地名（`descriptive`/`possessive`/`event`）・人名（`meaning`/`patronymic`）・
  家名（`clan`/`occupation`）・称号（`role_honorific`）を各パターン最低1件含む。
