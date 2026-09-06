# Dynamic Conlang Generator 設計仕様

実装状況は `docs/implementation_readiness.md` で追跡する。

## 1. システム構成

### 1.1 モジュール
- `src/autolang/dcg.py`
  - 辞書永続化、語生成、派生語生成、意味翻訳、統語（語順・マーカー）、候補生成
- `src/autolang/etymology.py`
  - 語根と意味場の管理、語族派生、音象徴に従う新語根の合成、固有名詞の命名、摩耗、借用適応、語源の記録と説明文
- `src/autolang/pipeline.py`
  - 自然言語入力の語句抽出、透過語・欠落概念・辞書・親言語・補完の順での語解決、訳文生成、翻訳履歴への記録
  - 漢字/カタカナ/英数の連なりを語句単位に分割し、透過語は原文のまま通す
- `src/autolang/ai_client.py`
  - OpenAI互換APIによる語句抽出とグロス付与（複数文を1回で処理）、意味場分類、由来案、欠落候補と迂言案
- `src/autolang/design_support.py`
  - 初期設計提案、プレビュー、設計改訂、派生規則提案、語彙見直し、設計の正規化と適用
- `src/autolang/speech.py`
  - 音節分割と発音ガイド、wav生成、外部TTS接続
- `src/autolang/mcp_adapter.py`
  - MCPツール呼び出し統合
- `src/autolang/web_service.py`
  - HTTP APIとUI、認可、レート制御、構造化ログ
- `src/autolang/export.py`
  - CSV/TSVエクスポート（列・並び順・状態フィルタ）、一括登録の入力解析、言語全体の入出力
- `src/autolang/worker.py`
  - AI/TTS接続設定（provider/model/api_base/api_key_env）
  - `api_base` / `api_key_env` は運用者が環境変数で許可した値のみ採用する
- `src/autolang/jsonutil.py`
  - AI応答JSONの抽出（コードフェンス除去）
- `src/autolang/cli.py`
  - ローカル確認用CLI（register/derive/translate/analyze/translate-text/speech）

### 1.2 外部依存
- OpenAI互換API（任意利用）
- 標準ライブラリHTTP実装
- テストのみ PyYAML（未導入ならOpenAPI整合テストはskip）

### 1.3 環境変数
| 変数 | 用途 |
|---|---|
| `OPENAI_API_KEY` | 既定のAPIキー |
| `DCG_API_BASE` | OpenAI互換エンドポイントの既定値 |
| `DCG_API_KEY_ENV` | APIキーを読む環境変数名の既定値 |
| `DCG_ALLOWED_API_BASES` | リクエストで指定を許すエンドポイント（カンマ区切り） |
| `DCG_ALLOWED_API_KEY_ENVS` | リクエストで指定を許すキー変数名（カンマ区切り） |
| `DCG_MODEL` / `DCG_TTS_MODEL` / `DCG_TTS_VOICE` | 既定モデル・音声 |
| `DCG_WRITE_TOKEN` | 書き込み系APIの認可トークン。未設定なら検証しない（ローカル利用） |
| `DCG_REQUIRE_LANGUAGE_ID` | `1` で `default` 言語を無効化し `language_id` を必須にする |
| `DCG_WRITE_RATE_PER_MINUTE` | 言語ごとの毎分書き込み上限 |

### 1.4 語生成経路
- 日本語→英語グロス→架空語 とする。理由は (a) 音韻規則をラテン文字列に一様に適用できる、(b) 同義の日本語（見る／視る）を同じグロスに寄せられる、(c) AI が返す抽出結果を言語非依存の中間表現にできる、の3点
- ローマ字（日本語音）経由は日本語の音韻に寄った言語になり作品の雰囲気を選べないため採らない。固有名詞は `origin=manual` で音写を直接登録するか、3.8 の命名で作る
- 語は無から作らない。グロスの意味場に語根があればそこから派生し、無ければ音象徴に従って新語根を作って語根として登録する。見出し語からの決定的合成は、グロスも意味場も得られないときの最後の手段
- 存在しない概念（3.10）は生成しない。翻訳の解決順で補完より前に判定する
- 異なる見出し語が同形になる場合は決定的採番で回避する（2.2 の一意性）。語形指定の登録が同形になる場合はエラーとする
- 候補提示は、複合・語根派生・新語幹の各方式に候補番号をシードとして混ぜ、指定数を決定的に生成する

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
- 配置: `dictionary/<language_id>/language.json`、`lexicon.json`、`roots.json`、`designs/<version>.json`、`history.jsonl`、`translations.jsonl`
- 従来の `dictionary/lexicon.json`（トップレベルが平坦な `日本語→架空語`）は `default` 言語の `canon` エントリとして読み込み、次回保存時に 2.2 の形式へ移行する。語源は空、意味場は未分類とする
- `default` 言語は `DCG_REQUIRE_LANGUAGE_ID=1` で無効化できる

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
- 状態: `provisional` は補完・写像で入った未確認語、`canon` は確定語、`deprecated` は翻訳に使わないが検索・履歴には残す語、`absent` は存在しない概念（`conlang` は null、`gap` を持つ）
- `locked`: 改訂・廃止・見直し適用の対象外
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

### 2.4 履歴
- `history.jsonl` に 1 操作 1 行で追記する
```json
{"id": "op-000123", "at": "2026-09-06T00:00:00Z", "op": "revise", "term": "狼", "before": {"conlang": "vorak"}, "after": {"conlang": "vorakh"}, "introduced_in": "第12話", "actor": "author"}
```
- 取り消しは対象操作 `id` を指す `undo` 操作として追記し、`before` を復元する。連続する複数操作の取り消しも同じ
- 一括確定・一括却下は対象の絞込条件（導入位置・期間・操作 ID 範囲）と対象語一覧を1操作として記録する
- 語根の追加・命名・借用・欠落の登録と解除（`set_gap` / `clear_gap`）も履歴に残る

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
- `semantic_fields[].glosses` は組み込み意味場表として AI 不可時の分類に使う。`affixes` は語族派生の分類接辞
- `sound_symbolism` は意味場ごとの音の重み。省略した意味場は `syllable` の一様分布
- `absent_fields` は意味場単位の欠落。その意味場に分類された語は、エントリが無ければ欠落として扱う
- AI の設計提案に含まれる欠落候補は `absent_fields` へ自動では入れない。作者が採用したものだけ 3.10 で登録する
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
  "mode_used": "ai|rule|dictionary",
  "at": "2026-09-06T00:00:00Z"
}
```
- 複数文の要求は文ごとにこの形を返し、`added_terms` と `gaps` は要求全体で重複なくまとめる
- `dry_run: true` のときは登録も履歴保存もせず、`added_terms` の代わりに `candidates` を返す。`gaps` は返す
- 翻訳履歴は `translations.jsonl` に追記する。語の改訂・却下・廃止時は `used_terms` を走査して影響件数を返す

### 2.7 一括登録の入力
- CSV 列: `term, gloss, pos, field, conlang, introduced_in, aliases, passthrough, note`（`gloss` と `aliases` は `;` 区切り）
- JSON: 同じキーの配列
- `conlang` があれば語形指定（`manual`）、無ければ設計と語族規則で生成する。いずれも `canon` で登録する
- 結果は行ごとに `{row, term, result: registered|skipped|error, reason}`

### 2.8 言語全体の入出力
- `language.json`、全 `designs/*.json`、`lexicon.json`、`roots.json`、`history.jsonl`、`translations.jsonl` を1つの JSON にまとめる
- 入力時は `language_id` の重複を拒否する。往復で内容が一致することを契約とする

## 3. 処理フロー

### 3.1 自然言語翻訳
1. 要求は `language_id`、文の配列、`introduced_in`、`mode`、`dry_run` を受け取る
2. 各文の内容語を次の順で照合する。先に当たった段で確定する
   1. 透過語
   2. 欠落概念（3.10）: 自言語の `absent` エントリ、自言語の `absent_fields`、親言語の欠落（子に語も欠落も無いとき）
   3. 自言語の辞書と別名
   4. 親言語の `canon` 語の写像（派生言語のとき）
3. 全語が解決できれば AI を呼ばず `mode_used=dictionary`
4. 未解決語があれば resolver で解析する。複数文は1回の AI 呼び出しにまとめ、グロスと意味場を同時に得る。AI 失敗時はルールベースへ切り替え、意味場は組み込み表で決める。解析後に意味場が `absent_fields` に当たる語は欠落として扱う
5. 新語を 3.3 の語生成で登録する（未登録のみ）。写像由来は `inherited`。いずれも `provisional` で入れ、`introduced_in`・設計版・語源を記録する。要求内の同じ新語は一度だけ登録する
6. 欠落概念を方針どおりに処理する（3.10）。`forbid` があれば要求全体を 400 で返し、`gaps` に理由を入れる
7. `ordered_terms` を統語規則で並べ、訳文を生成する。透過語は原文のまま、欠落は方針の出力を置く。語句は落とさない
8. `phonetic` を生成する
9. `dry_run` でなければ翻訳履歴に追記する
10. 文ごとの結果と要求全体の `added_terms`・`gaps` を返す

### 3.2 統語
1. 意味スロットは `subject / object / verb / time / location / past / negation / question / plural`
2. 言語設計の `word_order` で S/O/V を並べ、time・location は文頭に置く
3. 時制・否定・疑問・複数のマーカーは言語設計の `syntax` から取る。既定は末尾 `na` のみ
4. ルールベース解析は文末の「ない」「か」「たち／ら」から否定・疑問・複数を判定する

### 3.3 語生成
入力: グロス（無いこともある）、品詞、意味場（無いこともある）、語種（固有名詞・基本語・その他）。全段階は決定的。
1. 意味場の決定: 要求で指定 → AI 提案（3.1 で同時取得）→ `semantic_fields[].glosses` の一致 → 未分類
2. 複合語: グロスが複数なら構成語を個別に解決し、`compound_separator` で結合する。語源 `compound`
3. 語根派生: 意味場に語根があれば、既定の語根に対して次を順に試し、既存語・`reserved_forms` と同形にならない最初の形を採る。語源 `affix` / `ablaut`
   - 意味場の分類接辞をグロスに合う順（大小・野生/家畜・道具/行為など。合わなければ辞書順）で付ける
   - `ablaut` の母音交替
   - 音象徴に従う音節を1つ追加する
4. 新語根: 意味場に語根が無ければ、`sound_symbolism` の重みで音節を選んで 1〜2 音節の語根を合成し、`roots.json` に登録してから 3 を行う。未分類の意味場は一様分布で合成する。語源 `root`
5. 見出し語からの合成: グロスも意味場も無いときだけ、見出し語の SHA-256 で音節を選ぶ。結果は未分類の語根として登録する
6. 摩耗: 語種の摩耗度（`wear_rules.levels`）の回数だけ `wear_rules.steps` を先頭から適用する。各段階の形を語源 `wear` に残す。摩耗後が既存語と同形なら1段階戻す
7. 音韻規則 `phonology_replacements` を適用し、一意性を確認する
8. 候補提示は、方式（複合・語根派生・新語幹）と候補番号をシードに混ぜて指定数を作る。語族外の既存語と編集距離1の候補には警告を付ける

### 3.4 設計支援
1. 設定（ジャンル、トーン、参考言語、必須/禁則音素、既存固有名詞）を受け取る
2. OpenAI互換APIへ設計推論を委譲する。意味場・音象徴・命名パターン・摩耗規則・欠落候補を含む 2.5 の形で受け取る。失敗時はfallback設計を返す
3. プレビューは設計を保存せずサンプル語を返す
4. 改訂要求で改訂案を返す
5. 適用操作で設計を 2.5 の形式に正規化・検証して新版として保存し、言語の現行版を進める。欠落候補は適用の対象外として別に返す
6. 派生規則の提案は親言語の設計とサンプル語から 2.1 の `derivation` を返す
7. 語彙見直しの提案 `{term, current, suggested, reason}` のうち採用したものだけを改訂として辞書へ書き、旧形は別名に残す。`locked` は対象外。同じ語根を持つ語の一覧を併せて返す
8. 意味場分類・由来案・語源の説明文・欠落候補・迂言案は AI に委譲し、失敗時は組み込み表とテンプレート（`<語形> ＜ <構成語>「<意味>」`）で生成する

### 3.5 発話
1. 訳文を言語設計の音節構造で分割し、IPA 近似の発音ガイドを付けて `phonetic` とする。透過語は綴りのまま、欠落マーカーは休止
2. 外部TTS優先でwav生成する。入力は発音ガイド。声は要求の `tts_voice`。RIFF/WAVE 検証を通ったもののみ採用する
3. 失敗時はローカル合成wav（プレースホルダ音）を返す
4. 使用エンジンを `X-DCG-Engine` ヘッダ（MCPは `engine_used`）で返す

### 3.6 辞書の変更操作
- 確定: `provisional` → `canon`
- 却下: `provisional` エントリを削除する。影響する翻訳履歴の件数を返す
- 改訂: `conlang` を置き換え、旧形を `aliases` に追加する。影響件数と同じ語根の語一覧を返す
- 廃止: `status=deprecated`
- 凍結・解除: `locked` の切替
- 一括確定・却下: 導入位置・期間・操作 ID 範囲で対象を選ぶ
- 取り消し: 指定操作の `before` を復元する
- いずれも履歴へ追記し、失敗時は部分更新を残さない。`locked` の語への改訂・廃止はエラー

### 3.7 派生言語
1. 親言語と派生規則を指定して子言語を作る。派生規則は AI 提案または手入力
2. 子での翻訳は 3.1 の順で語を解決する。写像は親の `canon` 語の `conlang` に `phonology_map` と `suffix_map` を適用する。語源 `map` に親の語形を残す
3. 写像で得た語は子の辞書に `provisional`・`inherited` で入る。子で登録済みの語は写像より優先される
4. 親の欠落は子に継承される。子に語または `absent` エントリがあればそれが優先される（子では借用語として存在する、など）
5. 親の更新は子に自動反映しない。継承の再実行は、子に無い親の `canon` 語だけを写像して追加する明示操作

### 3.8 固有名詞の命名
入力: 種別（地名・人名・家名・称号）、由来の説明（日本語）、任意でパターン指定。
1. 由来から構成要素（例: 灰・森・村）を抽出する。AI に委譲し、失敗時はルール解析で内容語を取る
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
- 登録（`set_gap`）: 見出し語（グロス・意味場・別名を伴ってよい）に `status=absent` と `gap` を持つエントリを作る。意味場全体は設計の `absent_fields` へ書く。既に語があるものは登録できない（先に廃止する）
- 解除（`clear_gap`）: `absent` エントリを削除、または `absent_fields` から外す。以後は通常の補完に戻る
- 翻訳での処理（3.1 手順 6）。全て決定的
  - `circumlocution`: `expression` の各語を 3.1 の順で解決し、句として空白区切りで置く。構成語が未登録なら補完する
  - `borrow`: `source_language` の語を 3.9 で借用し、自言語に `provisional`・`loan` で登録して置く。`absent` エントリは残り、「外来語でのみ存在する」ことを示す
  - `untranslatable`: 設計の `gap_marker` を置く
  - `forbid`: 要求全体を 400 で返す。`dry_run` では 200 で `gaps` に `forbid` を列挙する
- 結果の `gaps` に `{term, strategy, rendered}` を積む。翻訳履歴にも残す
- 一覧（`list_gaps`）: `absent` エントリと `absent_fields` を、概念・方針・演出意図・導入位置で返す。エクスポートの `absent` フィルタと UI の一覧が使う
- 登録・変更・解除は履歴に残す

## 4. 認可・レート制御
- 書き込み系（登録・一括登録・確定・却下・改訂・廃止・凍結・設計適用・言語作成・入力・命名・借用・欠落の登録と解除）は `Authorization: Bearer <token>` を検証する。トークンは `DCG_WRITE_TOKEN`
- 書き込み系は言語ごとに毎分の操作数上限（`DCG_WRITE_RATE_PER_MINUTE`）を持ち、超過は 429 で返す

## 5. 可観測性
- 1リクエスト1行の JSON ログ（request id、path、`language_id`、`mode_used`、`engine_used`、追加語数、欠落概念数、所要時間、status）
- 見出し語・訳文本文は出さない

## 6. API設計
- `specs/openapi.yaml` を正とする
- 全エンドポイントは `language_id` を受け取り、未指定は `default`（無効化時は 400）
- 主要エンドポイント
  - 翻訳・音声: `POST /api/v1/translate/text`（文の配列・`dry_run`）、`POST /api/v1/speech`
  - 辞書: `GET/POST /api/v1/dictionary`（検索・絞込）、`POST /api/v1/dictionary/import`、`GET /api/v1/dictionary/export`（列・並び順・状態）、`POST /api/v1/dictionary/confirm`、`POST /api/v1/dictionary/reject`、`POST /api/v1/dictionary/revise`、`POST /api/v1/dictionary/deprecate`、`POST /api/v1/dictionary/lock`、`GET /api/v1/dictionary/history`、`POST /api/v1/dictionary/undo`
  - 語生成: `POST /api/v1/words/propose`（候補提示）、`POST /api/v1/names/coin`（命名）、`POST /api/v1/words/borrow`（借用）、`GET /api/v1/words/families`（語族一覧）
  - 欠落概念: `GET /api/v1/gaps`、`POST /api/v1/gaps`、`DELETE /api/v1/gaps/{term}`
  - 設計: `POST /api/v1/design/initial`、`POST /api/v1/design/preview`、`POST /api/v1/design/revise`、`POST /api/v1/design/apply`、`GET /api/v1/design`（版一覧・文法要点）、`POST /api/v1/design/review-lexicon`、`POST /api/v1/design/apply-review`
  - 言語: `GET/POST /api/v1/languages`、`POST /api/v1/languages/derive`、`GET /api/v1/languages/{id}/export`、`POST /api/v1/languages/import`
  - 翻訳履歴: `GET /api/v1/translations`、`POST /api/v1/translations/{id}/retranslate`

## 7. MCP設計
- `specs/mcp_tools.json` を正とする。ツール一覧は FR-07 に従う
- 全ツールは引数 `language_id` を受け取り、未指定は `default`
- 書き込み系ツールは仮登録までを既定とし、確定ツールは人の操作を想定する

## 8. 障害時挙動
- AI/TTS呼び出し失敗時は即時fallback。意味場分類・由来案・語源説明文・欠落候補・迂言案も組み込み表とテンプレートへ落ちる
- 辞書I/O異常時はエラーを返し、部分更新を避ける。語根の登録と語の登録は同じトランザクションで行う
- 内容語を1つも取り出せない入力（空文字・記号のみ）は400で拒否する
- 仮登録は失敗しても正典を汚さない。確定操作のみが `canon` を変更する
- 一括登録は行単位で独立し、エラー行があっても他の行は登録する
- `forbid` の欠落を含む翻訳は 400 で返し、登録も履歴保存も行わない

## 9. 将来拡張
- 辞書のDB化（SQLite/PostgreSQL等）
- 形態素解析器の導入（ルール解析の活用語尾・複合語分割の精度向上）
- 語彙見直しの一括適用と差分プレビュー
- 読者向け文法解説・語源ノートの文書生成
- 語域（敬語・古風・俗語）による語形変異
