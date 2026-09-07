# Dynamic Conlang Generator 設計仕様

実現方式は `docs/realization_options.md` の方式C（リポジトリ＋Skills＋決定的 CLI＋GitHub。必要時に MCP / Web API で包む）。実装状況は `docs/implementation_readiness.md` で追跡する。

## 1. システム構成

### 1.1 全体像
```mermaid
flowchart LR
  subgraph author["作者 / 編集"]
    CC["Claude Code + Skills<br/>.claude/skills/conlang-*"]
  end
  subgraph repo["リポジトリ"]
    D["dictionary/&lt;lang&gt;/<br/>language.json lexicon.json roots.json<br/>designs/N.json translations/*.jsonl"]
    PR["Pull Request = 仮登録"]
    M["main = 正典"]
  end
  subgraph ci["GitHub Actions"]
    L["lint"]
    X["export / speech / site"]
    P["Pages 辞書サイト"]
  end
  subgraph wrap["包装（必要時）"]
    MCP["MCP サーバ"]
    API["Web API / UI"]
  end
  CC -- "dcg &lt;subcommand&gt;" --> CLI["CLI 核 src/autolang"]
  CLI <--> D
  CC --> PR --> L --> M --> X --> P
  MCP --> CLI
  API --> CLI
```

- 判断と手順: Skills。設計と辞書を読み、CLI を呼び、ブランチにコミットして PR を開く。確定はしない
- 決定的処理: CLI 核。照合翻訳、語生成、摩耗、借用、写像、検証、出力、音声
- 正典化: PR のレビューとマージ。main が正典
- CI: PR で `lint`、マージで成果物生成と辞書サイト配信
- 包装: 他エージェント・外部システムからの利用が要る時点で CLI を MCP / Web API で包む（6 章）

### 1.2 モジュール
- `src/autolang/model.py`
  - 辞書エントリ・語根・欠落・翻訳履歴のデータ型。lexicon.json の読み書き（平坦な旧形式の読み込みを含む）
- `src/autolang/store.py`
  - 言語ディレクトリの入出力（language.json / lexicon.json / roots.json / designs / translations）、ファイルロック、言語全体の入出力
- `src/autolang/design.py`
  - 言語設計の既定値・正規化・検証、意味場表、文法要点
- `src/autolang/dcg.py`
  - 決定的な語生成（グロス・見出し語・複合・派生）、`RuleSet` の設計からの構築、統語（語順・マーカー）
- `src/autolang/lexicon.py`
  - 登録方針（一意性・予約語形・別名・状態）、語族優先の登録（3.3）、語根の保存、欠落の登録と解除、語の解決順（透過→欠落→辞書→親写像）、確定・却下・改訂・廃止・凍結、検索・絞込、継承の再実行
- `src/autolang/etymology.py`
  - 語根と意味場の管理、語族派生、音象徴に従う新語根の合成、固有名詞の命名、摩耗、借用適応、語源の説明文、語族一覧
- `src/autolang/pipeline.py`
  - 字種分割による語句抽出、複数文の翻訳、欠落方針の適用（迂言・借用・空所・禁止と意味場単位の欠落）、翻訳履歴の記録と再翻訳
- `src/autolang/lint.py`
  - 3.11 の検証
- `src/autolang/export.py`
  - CSV/TSV/JSON エクスポート（列・並び順・状態）、語源ノート、欠落一覧、一括登録
- `src/autolang/speech.py`
  - 音節分割による音韻表現、IPA 近似の発音ガイド、wav 生成、外部 TTS 接続と検証
- `src/autolang/site.py`
  - 辞書サイトの静的生成（辞書・検索・語源・語族・欠落・文法要点・訳文と音声）。標準ライブラリのみ
- `src/autolang/ai_client.py`
  - CLI 単体や CI から LLM を使うときの OpenAI 互換クライアント。Skills 実行時は Claude が担うため使わない
- `src/autolang/design_support.py`
  - 設計案の提案・改訂・プレビュー、派生規則の提案、見直しの提案と適用、意味場分類・語源説明文・欠落候補・迂言案。OpenAI 互換経路とルールベース fallback
- `src/autolang/jsonutil.py`
  - LLM 応答 JSON の抽出（コードフェンス除去）
- `src/autolang/cli.py`
  - 全サブコマンドの入口。入出力は JSON。契約は `specs/cli.json`
- `.claude/skills/conlang-*/SKILL.md`
  - Skills の手順書（1.5）
- `.github/workflows/`
  - `lint.yml`、`artifacts.yml`、任意で `nightly.yml`（1.6）
- `.github/CODEOWNERS`
  - 凍結語を含むファイル、設計ファイルのレビュー必須化

### 1.3 外部依存
- GitHub（リポジトリ、Actions、Pages）
- Claude Code または GitHub 連携した Claude（Skills の実行）
- 外部 TTS API（任意。無ければローカル音）
- OpenAI 互換 API（任意。CLI 単体・CI で LLM を使うときのみ）
- 標準ライブラリ HTTP 実装。テストのみ PyYAML（未導入なら OpenAPI 整合テストは skip）

### 1.4 環境変数
| 変数 | 用途 |
|---|---|
| `DCG_REQUIRE_LANGUAGE_ID` | `1` で `default` 言語を無効化し `language_id` を必須にする |
| `DCG_ALLOW_PROVISIONAL_ON_MAIN` | `1` で main 上の `provisional` を lint の警告に格下げする |
| `DCG_TTS_API_KEY_ENV` / `DCG_TTS_API_BASE` / `DCG_TTS_MODEL` / `DCG_TTS_VOICE` | 外部 TTS。CI では secrets から渡す |
| `OPENAI_API_KEY` / `DCG_API_BASE` / `DCG_API_KEY_ENV` / `DCG_ALLOWED_API_BASES` / `DCG_ALLOWED_API_KEY_ENVS` / `DCG_MODEL` | CLI 単体・CI で LLM を使うときの接続先と許可リスト |
| `DCG_WRITE_TOKEN` / `DCG_WRITE_RATE_PER_MINUTE` | 包装層（Web API）の認可トークンとレート制御 |

### 1.5 Skills
各 Skill は次を共通手順とする。
1. `dictionary/<language_id>/language.json` と現行の `designs/<version>.json`、必要な範囲の `lexicon.json` と `roots.json` を読む
2. 判断が要る部分（語句抽出、意味場、由来、採否の提案）を行い、決定的処理は CLI を呼ぶ
3. 書き込みは作業ブランチに行い、`dcg lint` を通す
4. 1 操作 1 コミット。コミットメッセージは 2.4 の規約に従う
5. Pull Request を開き、要約（追加語・欠落・警告・影響件数）を本文に書く。マージはしない

| Skill | 手順の骨子 | UC |
|---|---|---|
| `conlang-design` | 設定の聞き取り → 設計案（意味場・音象徴・命名・摩耗・欠落候補） → `preview` → 採否 → `designs/N.json` と `language.json` の現行版更新 → PR | 01, 06 |
| `conlang-translate` | 台詞と導入位置を受ける → `translate --dictionary-only` → 未解決語の意味場判定と欠落確認 → `propose --field` から採用（LLM 案も可、`lint` を通す）→ `provisional` で追記 → `translations/<episode>.jsonl` 追記 → `lint` → PR | 03, 11, 17, 19 |
| `conlang-import` | CSV を読む → 語形指定は `manual`、無指定は `propose` → `import --dry-run` → 適用 → PR | 02 |
| `conlang-name` | 由来を構成語に分解 → 未登録構成語を補完 → `coin-name` → 採否 → PR | 16 |
| `conlang-review` | 絞込 → 提案 `{term, current, suggested, reason}` → `impact` と語根波及 → 採用分を `revise`（旧形は別名）→ PR | 05 |
| `conlang-derive` | 親と派生規則（提案可）→ `derive-language` → 借用は `borrow` → PR | 07, 18 |
| `conlang-export` | `export` / `families` / `gaps` / 文法要点を整えて設定資料にまとめる | 09 |

### 1.6 GitHub Actions
| ワークフロー | 契機 | 内容 |
|---|---|---|
| `lint.yml` | PR、main への push | `python -m unittest` と `dcg lint --base origin/main`。凍結語の差分、main の `provisional`、再翻訳不一致で失敗。結果要約を PR のチェックに出す |
| `artifacts.yml` | main への push | `export`（CSV/TSV・語源ノート・語族・欠落）、変更された訳文の `speech`、辞書サイトの静的生成と Pages 配信 |
| `nightly.yml`（任意） | schedule | 未翻訳の台詞ファイルを OpenAI 互換 API で翻訳し PR を開く。無人運用が要るときだけ有効化 |

### 1.7 語生成経路
- 日本語→英語グロス→架空語 とする。理由は (a) 音韻規則をラテン文字列に一様に適用できる、(b) 同義の日本語（見る／視る）を同じグロスに寄せられる、(c) LLM が返す抽出結果を言語非依存の中間表現にできる、の3点
- ローマ字（日本語音）経由は日本語の音韻に寄った言語になり作品の雰囲気を選べないため採らない。固有名詞は `origin=manual` で音写を直接登録するか、3.8 の命名で作る
- 語は無から作らない。グロスの意味場に語根があればそこから派生し、無ければ音象徴に従って新語根を作って語根として登録する。見出し語からの決定的合成は、グロスも意味場も得られないときの最後の手段
- 存在しない概念（3.10）は生成しない。翻訳の解決順で補完より前に判定する
- 候補は決定的経路（`propose`）と LLM 経路の両方から出てよい。どちらも `lint` を通し、採用語はコミットで固定する
- 異なる見出し語が同形になる場合は決定的採番で回避する（2.2 の一意性）。語形指定の登録が同形になる場合はエラーとする

## 2. データモデル

### 2.1 言語
```json
{
  "language_id": "old-vrax",
  "name": "古ヴラクス語",
  "parent_language_id": "default",
  "derivation": {
    "phonology_map": [["v", "w"], ["k", "kh"]],
    "suffix_map": {"in": "en"}
  },
  "current_design_version": 2
}
```
- 配置: `dictionary/<language_id>/language.json`、`lexicon.json`、`roots.json`、`designs/<version>.json`、`translations/<introduced_in>.jsonl`
- 従来の `dictionary/lexicon.json`（トップレベルが平坦な `日本語→架空語`）は `default` 言語の `canon` エントリとして読み込み、次回保存時に 2.2 の形式へ移行する。語源は空、意味場は未分類とする
- `default` 言語は `DCG_REQUIRE_LANGUAGE_ID=1` で無効化できる
- `lexicon.json` はキー順（見出し語）で1エントリ1行に整形して保存し、PR の差分を小さくする

### 2.2 辞書エントリ
```json
{
  "language_id": "default",
  "entries": {
    "狼": {
      "conlang": "vorak",
      "gloss": ["wolf"],
      "pos": "noun",
      "field": "beast",
      "origin": "gloss",
      "status": "canon",
      "locked": false,
      "passthrough": false,
      "aliases": ["おおかみ", "オオカミ"],
      "etymology": {
        "root": "vor",
        "steps": [
          {"op": "root", "form": "vor", "meaning": "wild animal"},
          {"op": "affix", "form": "vorak", "detail": "beast:large"}
        ],
        "loan_from": null
      },
      "introduced_in": "第1話",
      "created_at": "2026-09-06T00:00:00Z",
      "design_version": 1,
      "note": ""
    },
    "嘘": {
      "conlang": null,
      "gloss": ["lie"],
      "pos": "noun",
      "field": "speech",
      "status": "absent",
      "gap": {
        "strategy": "circumlocution",
        "expression": ["曲がる", "言葉"],
        "source_language": null,
        "note": "この民は嘘の概念を持たない。嘘を指すときは「曲がった言葉」と言う"
      },
      "introduced_in": "第1話",
      "created_at": "2026-09-06T00:00:00Z",
      "design_version": 1
    }
  }
}
```
- 一意性: `conlang` は言語内で一意。生成時の衝突は見出し語に採番を加えて再生成する。語形指定の衝突はエラー
- 別名: 同一エントリへの別見出し。翻訳時の照合に使い、エクスポートでは主見出しに畳む
- 状態: `provisional` は補完・写像で入った未確認語（ブランチ上に置く）、`canon` は確定語、`deprecated` は翻訳に使わないが検索には残す語、`absent` は存在しない概念（`conlang` は null、`gap` を持つ）
- `locked`: 改訂・廃止・見直し適用の対象外。`lint --base` が base ブランチとの差分で変更を検出する
- `passthrough`: 翻訳で原文のまま出力し、`phonetic`・音声でも綴りのまま扱う
- 由来 `inherited` は親言語からの写像、`loan` は他言語からの借用
- `etymology.steps` は成立過程を順に持つ。`op` は `root` / `compound` / `affix` / `ablaut` / `wear` / `loan` / `map`
- `gap.strategy` は `circumlocution` / `borrow` / `untranslatable` / `forbid`。`expression` は迂言のときの見出し語列、`source_language` は借用のときの借用元

### 2.3 語根
```json
{
  "roots": {
    "vor": {"field": "beast", "meaning": "wild animal", "created_at": "2026-09-06T00:00:00Z", "design_version": 1}
  }
}
```
- 語根は語ではなく、語の材料。辞書エントリからは `etymology.root` で参照する
- 意味場ごとに複数あってよい。派生に使う語根は、その意味場で最も古い語根を既定とし、候補提示では他の語根も出す

### 2.4 履歴（git）
- 履歴は git のコミットで保持する。別の履歴ファイルは持たない
- 1 操作 1 コミット。件名は `dcg(<language_id>): <op> <term> [<introduced_in>]`。`op` は `register` / `confirm` / `reject` / `revise` / `deprecate` / `lock` / `unlock` / `alias` / `set-gap` / `clear-gap` / `apply-design` / `derive` / `import` / `translate`
- 本文に変更前後の要点（改訂なら旧形→新形、影響件数）を書く
- 取り消しは `git revert`。一括確定・却下は話単位の PR のマージ・クローズ
- 監査は `git log -- dictionary/<language_id>/` と PR のレビュー履歴

### 2.5 言語設計
```json
{
  "version": 3,
  "model_language": "basque-like",
  "phonology_replacements": [["th", "z"], ["w", "v"]],
  "syllable": {"onsets": ["v", "k", "m", "s", "r", "l", "n"], "nuclei": ["a", "e", "i", "o", "u"], "codas": ["", "n", "r", "k"]},
  "phoneme_constraints": {"required": ["k", "r"], "forbidden": ["f"]},
  "reserved_forms": ["Vrax", "Sylva"],
  "derivational_suffixes": {"clan": "in", "trait": "is", "people": "or", "child": "el"},
  "syntax": {"word_order": "SOV", "past": "na", "negation": "ne", "question": "ka", "plural": "-i"},
  "naming_policy": {"compound_separator": "-"},
  "semantic_fields": {
    "beast": {"glosses": ["wolf", "dog", "fox", "bear", "animal"], "affixes": {"large": "ak", "small": "ik", "tame": "el"}},
    "sacred": {"glosses": ["god", "temple", "prayer", "holy"], "affixes": {"place": "an", "person": "or"}},
    "war": {"glosses": ["sword", "shield", "knight", "battle"], "affixes": {"tool": "or", "act": "ta"}}
  },
  "sound_symbolism": {
    "beast": {"onsets": {"v": 3, "r": 2, "g": 2}, "nuclei": {"o": 2, "a": 2}},
    "sacred": {"onsets": {"l": 3, "s": 2, "n": 2}, "nuclei": {"a": 3, "e": 2}, "codas": {"": 3}},
    "war": {"onsets": {"k": 3, "t": 2, "d": 2}, "codas": {"k": 2, "r": 2}}
  },
  "ablaut": [["a", "i"], ["o", "e"]],
  "wear_rules": {
    "levels": {"proper": 2, "basic": 1, "default": 0},
    "steps": ["drop_unstressed_vowel", "assimilate_cluster", "drop_final_coda"]
  },
  "name_patterns": {
    "place": ["descriptive", "possessive", "event"],
    "person": ["meaning", "patronymic"],
    "family": ["clan", "occupation"],
    "title": ["role_honorific"],
    "affixes": {"place": "an", "person_m": "os", "person_f": "ia", "honorific": "va"}
  },
  "absent_fields": {
    "sea": {"strategy": "untranslatable", "note": "内陸の民。海を見たことがない"}
  },
  "gap_marker": "—"
}
```
- 語生成規則（`RuleSet`）はこの JSON から構築する。設計ファイルが無い言語は組み込み既定値を版 1 として扱う。組み込み既定値は意味場を数個（獣・自然・神聖・戦・人・言葉）と汎用の音象徴を持ち、言語設計で上書き・追加・削除できる
- 全版を `designs/<version>.json` に保持する。適用すると版が進む。既存エントリと語根は再生成しない
- `reserved_forms` は既存固有名詞など、生成語が同形になってはならない語形。生成・候補提示で回避する
- `semantic_fields[].glosses` は組み込み意味場表として LLM 不使用時の分類に使う。`affixes` は語族派生の分類接辞
- `sound_symbolism` は意味場ごとの音の重み。省略した意味場は `syllable` の一様分布
- `absent_fields` は意味場単位の欠落。その意味場に分類された語は、エントリが無ければ欠落として扱う
- 設計案に含まれる欠落候補は `absent_fields` へ自動では入れない。作者が採用したものだけ 3.10 で登録する
- プレビューは設計を保存せずに `RuleSet` を作り、与えたグロスでサンプル語を返す
- 文法の要点は `syntax` と `derivational_suffixes` から生成する

### 2.6 翻訳結果と翻訳履歴
```json
{
  "id": "tr-000045",
  "language_id": "default",
  "design_version": 3,
  "introduced_in": "第12話",
  "source_text": "昨日森で狼を見た",
  "translation": "nava sylva vorak mir na",
  "phonetic": "na.va | syl.va | vo.rak | mir | na",
  "semantics": {"time": "yesterday", "location": "forest", "object": "wolf", "verb": "see", "past": true},
  "used_terms": ["昨日", "森", "狼", "見る"],
  "added_terms": [{"term": "狼", "conlang": "vorak", "status": "provisional", "field": "beast", "root": "vor"}],
  "gaps": [{"term": "嘘", "strategy": "circumlocution", "rendered": "kurvo lema"}],
  "mode_used": "dictionary|llm|rule",
  "at": "2026-09-06T00:00:00Z"
}
```
- 複数文の要求は文ごとにこの形を返し、`added_terms` と `gaps` は要求全体で重複なくまとめる
- `dry_run: true` のときは登録も履歴保存もせず、`added_terms` の代わりに `candidates` を返す。`gaps` は返す
- 翻訳履歴は `translations/<introduced_in>.jsonl` に追記し、翻訳と同じ PR でコミットする。`impact` は `used_terms` を走査して影響件数を返す
- `lint` は `used_terms` が全て `canon` の訳文について `translate --dictionary-only` の結果と一致することを確認する

### 2.7 一括登録の入力
- CSV 列: `term, gloss, pos, field, conlang, introduced_in, aliases, passthrough, note`（`gloss` と `aliases` は `;` 区切り）
- JSON: 同じキーの配列
- `conlang` があれば語形指定（`manual`）、無ければ設計と語族規則で生成する。いずれも `canon` で登録する
- 結果は行ごとに `{row, term, result: registered|skipped|error, reason}`

### 2.8 言語全体の入出力
- `language.json`、全 `designs/*.json`、`lexicon.json`、`roots.json`、全 `translations/*.jsonl` を1つの JSON にまとめる
- 入力時は `language_id` の重複を拒否する。往復で内容が一致することを契約とする

## 3. 処理フロー

### 3.1 自然言語翻訳
1. 要求は `language_id`、文の配列、`introduced_in`、`dry_run` を受け取る
2. 各文の内容語を次の順で照合する。先に当たった段で確定する
   1. 透過語
   2. 欠落概念（3.10）: 自言語の `absent` エントリ、自言語の `absent_fields`、親言語の欠落（子に語も欠落も無いとき）
   3. 自言語の辞書と別名
   4. 親言語の `canon` 語の写像（派生言語のとき）
3. 全語が解決できれば LLM を使わず `mode_used=dictionary`。`--dictionary-only` はここで止まり、未解決語を列挙して返す
4. 未解決語があれば解析する。Skills 実行時は Claude が語句・グロス・意味場を判断し、CLI 単体・CI では OpenAI 互換 API を1回呼ぶ。失敗時はルールベース（字種分割）へ切り替え、意味場は組み込み表で決める。解析後に意味場が `absent_fields` に当たる語は欠落として扱う
5. 新語を 3.3 の語生成で登録する（未登録のみ）。写像由来は `inherited`。いずれも `provisional` で入れ、`introduced_in`・設計版・語源を記録する。要求内の同じ新語は一度だけ登録する
6. 欠落概念を方針どおりに処理する（3.10）。`forbid` があれば要求全体をエラーで返し、`gaps` に理由を入れる
7. `ordered_terms` を統語規則で並べ、訳文を生成する。透過語は原文のまま、欠落は方針の出力を置く。語句は落とさない
8. `phonetic` を生成する
9. `dry_run` でなければ翻訳履歴に追記する
10. 文ごとの結果と要求全体の `added_terms`・`gaps` を返す。Skill はこれをブランチにコミットして PR を開く

### 3.2 統語
1. 意味スロットは `subject / object / verb / time / location / past / negation / question / plural`
2. 言語設計の `word_order` で S/O/V を並べ、time・location は文頭に置く
3. 時制・否定・疑問・複数のマーカーは言語設計の `syntax` から取る。既定は末尾 `na` のみ
4. ルールベース解析は文末の「ない」「か」「たち／ら」から否定・疑問・複数を判定する

### 3.3 語生成
入力: グロス（無いこともある）、品詞、意味場（無いこともある）、語種（固有名詞・基本語・その他）。CLI の各段階は決定的。
1. 意味場の決定: 要求で指定 → LLM の判断（3.1 手順 4 で同時取得）→ `semantic_fields[].glosses` の一致 → 未分類
2. 複合語: グロスが複数なら構成語を個別に解決し、`compound_separator` で結合する。語源 `compound`
3. 語根派生: 意味場に語根があれば、既定の語根に対して次を順に試し、既存語・`reserved_forms` と同形にならない最初の形を採る。語源 `affix` / `ablaut`
   - 意味場の分類接辞をグロスに合う順（大小・野生/家畜・道具/行為など。合わなければ辞書順）で付ける
   - `ablaut` の母音交替
   - 音象徴に従う音節を1つ追加する
4. 新語根: 意味場に語根が無ければ、`sound_symbolism` の重みで音節を選んで 1〜2 音節の語根を合成し、`roots.json` に登録してから 3 を行う。未分類の意味場は一様分布で合成する。語源 `root`
5. 見出し語からの合成: グロスも意味場も無いときだけ、見出し語の SHA-256 で音節を選ぶ。結果は未分類の語根として登録する
6. 摩耗: 語種の摩耗度（`wear_rules.levels`）の回数だけ `wear_rules.steps` を先頭から適用する。各段階の形を語源 `wear` に残す。摩耗後が既存語と同形なら1段階戻す
7. 音韻規則 `phonology_replacements` を適用し、一意性を確認する
8. 候補提示（`propose`）は、方式（複合・語根派生・新語幹）と候補番号をシードに混ぜて指定数を作る。語族外の既存語と編集距離1の候補には警告を付ける。LLM が独自に作った候補も `lint` が同じ規則で検査する

### 3.4 設計支援
1. 設定（ジャンル、トーン、参考言語、必須/禁則音素、既存固有名詞）を受け取る
2. 設計案を作る。Skills 実行時は Claude が 2.5 の形で書き、CLI 単体・CI では OpenAI 互換 API に委譲する。失敗時は fallback 設計
3. プレビューは設計を保存せずサンプル語を返す
4. 改訂要求で改訂案を返す
5. 適用操作で設計を 2.5 の形式に正規化・検証して `designs/<version>.json` に保存し、`language.json` の現行版を進める。欠落候補は適用の対象外として別に返す
6. 派生規則の提案は親言語の設計とサンプル語から 2.1 の `derivation` を返す
7. 語彙見直しの提案 `{term, current, suggested, reason}` のうち採用したものだけを改訂として辞書へ書き、旧形は別名に残す。`locked` は対象外。同じ語根を持つ語の一覧を併せて返す
8. 意味場分類・由来案・語源の説明文・欠落候補・迂言案は LLM が出し、不使用時は組み込み表とテンプレート（`<語形> ＜ <構成語>「<意味>」`）で生成する

### 3.5 発話
1. 訳文を言語設計の音節構造で分割し、IPA 近似の発音ガイドを付けて `phonetic` とする。透過語は綴りのまま、欠落マーカーは休止
2. 外部TTS優先でwav生成する。入力は発音ガイド。声は要求の `tts_voice`。RIFF/WAVE 検証を通ったもののみ採用する
3. 失敗時はローカル合成wav（プレースホルダ音）を返す
4. 使用エンジンを結果 JSON の `engine_used` で返す。包装層は `X-DCG-Engine` ヘッダにも出す
5. CI は main にマージされた翻訳履歴の新規訳文について wav を生成し、辞書サイトに置く

### 3.6 辞書の変更操作
- 確定: `provisional` → `canon`。Skill が PR の最終コミットで行う（`confirm --pr`）か、マージ後に `artifacts.yml` が自動コミットする。運用設定で選ぶ
- 却下: `provisional` エントリを削除する。影響する翻訳履歴の件数を返す
- 改訂: `conlang` を置き換え、旧形を `aliases` に追加する。影響件数と同じ語根の語一覧を返す
- 廃止: `status=deprecated`
- 凍結・解除: `locked` の切替
- 一括確定・却下: 話単位の PR のマージ・クローズ。または `confirm --introduced-in`
- 取り消し: `git revert`
- いずれも 1 操作 1 コミット。`locked` の語への改訂・廃止は CLI と `lint` の両方でエラー

### 3.7 派生言語
1. 親言語と派生規則を指定して子言語を作る。派生規則は LLM 提案または手入力
2. 子での翻訳は 3.1 の順で語を解決する。写像は親の `canon` 語の `conlang` に `phonology_map` と `suffix_map` を適用する。語源 `map` に親の語形を残す
3. 写像で得た語は子の辞書に `provisional`・`inherited` で入る。子で登録済みの語は写像より優先される
4. 親の欠落は子に継承される。子に語または `absent` エントリがあればそれが優先される
5. 親の更新は子に自動反映しない。継承の再実行は、子に無い親の `canon` 語だけを写像して追加する明示操作

### 3.8 固有名詞の命名
入力: 種別（地名・人名・家名・称号）、由来の説明（日本語）、任意でパターン指定。
1. 由来から構成要素（例: 灰・森・村）を抽出する。Skill 実行時は Claude、CLI 単体ではルール解析で内容語を取る
2. 構成語を辞書で解決し、未登録なら 3.3 で補完する（`provisional`）。構成語が欠落概念ならエラーにし、迂言の語で組み立て直せるよう欠落を返す
3. 種別のパターンで組み立てる
   - 地名 `descriptive`: 修飾語＋名詞＋地名接辞。`possessive`: 人名＋地名接辞。`event`: 動詞語幹＋地名接辞
   - 人名 `meaning`: 意味語＋性別・役割の名前接辞。`patronymic`: 親の名＋`child` 接辞
   - 家名 `clan`: 地名または人名＋`clan` 接辞。`occupation`: 職業語＋`clan` 接辞
   - 称号 `role_honorific`: 役職語＋敬称接辞
4. 固有名詞の摩耗度で 3.3 の摩耗を適用する。元の複合形と各段階を語源に残す
5. 候補を返す。選択されたものを品詞 `proper` で登録する

### 3.9 借用
1. 借用元言語と語を指定する
2. 借用先の `phoneme_constraints.forbidden` に含まれる音を、借用先の音素目録で最も近い音（調音位置と方法の距離表）に置き換える
3. 借用先の `syllable` に収まらない連続子音・末尾には、借用先で最も頻度の高い母音を挿入する
4. 語源 `loan` に借用元言語と元の語形を残し、`origin=loan` で登録する。借用元の改訂は追跡しない

### 3.10 存在しない概念
- 登録（`set-gap`）: 見出し語に `status=absent` と `gap` を持つエントリを作る。意味場全体は設計の `absent_fields` へ書く。既に語があるものは登録できない（先に廃止する）
- 解除（`clear-gap`）: `absent` エントリを削除、または `absent_fields` から外す。以後は通常の補完に戻る
- 翻訳での処理（3.1 手順 6）。全て決定的
  - `circumlocution`: `expression` の各語を 3.1 の順で解決し、句として空白区切りで置く。構成語が未登録なら補完する
  - `borrow`: `source_language` の語を 3.9 で借用し、自言語に `provisional`・`loan` で登録して置く。`absent` エントリは残り、「外来語でのみ存在する」ことを示す
  - `untranslatable`: 設計の `gap_marker` を置く
  - `forbid`: 要求全体をエラーで返す。`dry_run` では成功として `gaps` に `forbid` を列挙する
- 結果の `gaps` に `{term, strategy, rendered}` を積む。翻訳履歴にも残す
- 一覧（`gaps`）: `absent` エントリと `absent_fields` を、概念・方針・演出意図・導入位置で返す。エクスポートと辞書サイトが使う

### 3.11 検証（`lint`）
- 対象: 指定言語の全ファイル。`--base <ref>` で base との差分検査を加える
- 検査項目と重さ
  - スキーマ違反、`conlang` の重複、`absent` に `conlang` がある、`gap` の方針が不正: エラー
  - `--base` で `locked` の語の `conlang` / `status` が変わった: エラー
  - `translations/*` の訳文に `absent` 語や `absent_fields` の語が架空語として現れる: エラー
  - `passthrough` 語が架空語で置換されている: エラー
  - `used_terms` が全て `canon` の訳文が `translate --dictionary-only` と一致しない: エラー
  - main 上の `provisional`: エラー（`DCG_ALLOW_PROVISIONAL_ON_MAIN=1` で警告）
  - 語族外の既存語と編集距離1: 警告
  - `provisional` のまま 30 日以上: 警告
- 出力は JSON（項目・件数・対象語）と終了コード。CI は要約を PR のチェックに載せる

## 4. 認可・保護
- 辞書への書き込みは PR 経由。main はブランチ保護（必須チェック `lint`、必須レビュー）
- `.github/CODEOWNERS` で `dictionary/*/designs/` と凍結語を含む言語のディレクトリにレビュー担当を割り当てる
- 包装層（Web API）を提供する場合は `DCG_WRITE_TOKEN` と `DCG_WRITE_RATE_PER_MINUTE` で認可とレート制御を行う

## 5. 可観測性
- 運用記録は PR・コミット・Actions ログ
- CLI の結果 JSON（`mode_used`、追加語数、欠落数、警告）を `lint.yml` が PR のチェック要約に出す。見出し語・訳文本文は要約に出さない
- 包装層は 1 リクエスト 1 行の JSON ログ

## 6. 包装契約（方式C）
- CLI の契約は `specs/cli.json`（コマンド・引数・出力キー・エントリ構造）。`tests/test_cli.py` が全コマンドを実行して一致を検証する
- 包装（MCP サーバ / Web API）が必要になった時点で、`specs/cli.json` から 1 コマンド 1 ツール／1 エンドポイントの契約を導出する。包装層は CLI 核を呼ぶだけで、独自の状態を持たない
- 包装層のテストは、同じ入力に対して CLI と同じ JSON を返すことを検証する

## 7. 障害時挙動
- LLM 不使用・失敗時: 既登録語の照合翻訳、検証、エクスポート、ローカル音声は動く。補完はルールベースへ、意味場分類・由来案・語源説明文・欠落候補・迂言案は組み込み表とテンプレートへ落ちる
- TTS 失敗時: ローカル合成 wav
- 辞書 I/O 異常時: エラーを返し、部分更新を残さない。語根の登録と語の登録は同じコミットに入れる
- 内容語を1つも取り出せない入力（空文字・記号のみ）はエラー
- 仮登録は PR に閉じ、正典（main）を汚さない。`lint` が通らない PR はマージできない
- 一括登録は行単位で独立し、エラー行があっても他の行は登録する
- `forbid` の欠落を含む翻訳はエラーで返し、登録も履歴保存も行わない

## 8. 将来拡張
- 辞書のDB化（JSON を読み込む。CLI の契約は不変）
- 形態素解析器の導入（ルール解析の活用語尾・複合語分割の精度向上）
- 語彙見直しの一括適用と差分プレビュー
- 読者向け文法解説・語源ノートの文書生成
- 語域（敬語・古風・俗語）による語形変異
