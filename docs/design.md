# Dynamic Conlang Generator 設計仕様

実装状況は `docs/implementation_readiness.md` で追跡する。

## 1. システム構成

### 1.1 モジュール
- `src/autolang/dcg.py`
  - 辞書永続化、語生成、派生語生成、意味翻訳、統語（語順・マーカー）
  - グロスなし語は SHA-256 由来の音節列で決定的に生成し、既存語と衝突させない
- `src/autolang/pipeline.py`
  - 自然言語入力の語句抽出、辞書補完、訳文生成
  - 漢字/カタカナ/英数の連なりを語句単位に分割し、未登録語は仮登録する
- `src/autolang/ai_client.py`
  - OpenAI互換APIによる語句抽出とグロス付与
- `src/autolang/design_support.py`
  - 初期設計提案、設計改訂、語彙見直し、設計の正規化と適用
- `src/autolang/speech.py`
  - 音韻表現生成、wav生成、外部TTS接続
- `src/autolang/mcp_adapter.py`
  - MCPツール呼び出し統合
- `src/autolang/web_service.py`
  - HTTP APIとUI
- `src/autolang/export.py`
  - CSV/TSVエクスポート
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

### 1.4 語生成経路
- 日本語→英語グロス→架空語 とする。理由は (a) 音韻規則をラテン文字列に一様に適用できる、(b) 同義の日本語（見る／視る）を同じグロスに寄せられる、(c) AI が返す抽出結果を言語非依存の中間表現にできる、の3点
- ローマ字（日本語音）経由は日本語の音韻に寄った言語になり作品の雰囲気を選べないため採らない。固有名詞は `origin=manual` で音写を直接登録する
- グロスが得られない語は見出し語から決定的に合成する
- 異なる見出し語が同形になる場合は決定的採番で回避する（2.2 の一意性）

## 2. データモデル

### 2.1 言語
- 言語は `language_id` で識別する。辞書と言語設計を1組ずつ持つ
- 配置: `dictionary/<language_id>/lexicon.json`、`dictionary/<language_id>/design.json`
- 従来の `dictionary/lexicon.json`（トップレベルが平坦な `日本語→架空語`）は `default` 言語の `canon` エントリとして読み込み、次回保存時に 2.2 の形式へ移行する

### 2.2 辞書
```json
{
  "language_id": "default",
  "design_version": 3,
  "entries": {
    "狼": {
      "conlang": "vorak",
      "gloss": ["wolf"],
      "pos": "noun",
      "origin": "gloss",
      "status": "canon",
      "aliases": ["おおかみ", "オオカミ"],
      "introduced_in": "第1話",
      "created_at": "2026-09-06T00:00:00Z"
    }
  },
  "history": [
    {"at": "2026-09-06T00:00:00Z", "op": "register", "term": "狼", "conlang": "vorak"}
  ]
}
```
- 一意性: `conlang` は言語内で一意。衝突時は見出し語に採番を加えて再生成する
- 別名: `aliases` は同一エントリへの別見出し。翻訳時の照合に使い、エクスポートでは主見出しに畳む
- 状態: `provisional` は自動補完で入った未確認語、`canon` は確定語、`deprecated` は翻訳に使わないが検索・履歴には残す語
- 履歴: `history` は追記のみ。`undo` は直前の操作の逆操作を追記する

### 2.3 言語設計
```json
{
  "version": 3,
  "model_language": "basque-like",
  "phonology_replacements": [["th", "z"], ["w", "v"]],
  "syllable": {"onsets": ["v", "k", "m"], "nuclei": ["a", "e", "i"], "codas": ["", "n", "r"]},
  "derivational_suffixes": {"clan": "in", "trait": "is", "people": "or", "child": "el"},
  "syntax": {"word_order": "SOV", "past": "na", "negation": "ne", "question": "ka", "plural": "-i"},
  "naming_policy": {"compound_separator": "-"}
}
```
- 語生成規則（`RuleSet`）はこの JSON から構築する。設計ファイルが無い言語は組み込み既定値を版 1 として扱う
- 設計を適用すると版が進む。既存エントリは再生成しない。版差は各エントリの `design_version` で追跡する

### 2.4 翻訳結果
```json
{
  "source_text": "昨日森で狼を見た",
  "translation": "nava sylva vorak mir na",
  "phonetic": "na.va | syl.va | vo.rak | mir | na",
  "semantics": {"time": "yesterday", "location": "forest", "object": "wolf", "verb": "see", "past": true},
  "added_terms": [{"term": "狼", "conlang": "vorak", "status": "provisional"}],
  "ordered_terms": ["昨日", "森", "狼", "見る"],
  "mode_used": "ai|rule|dictionary"
}
```
- `dry_run: true` のときは登録せず、`added_terms` の代わりに `candidates` を返す

## 3. 処理フロー

### 3.1 自然言語翻訳
1. 入力文の内容語を辞書と別名で照合する。全語が解決できれば AI を呼ばず `mode_used=dictionary`
2. 未解決語があれば resolver で解析する。AI 失敗時はルールベースへ切り替える
3. `required_terms` を辞書へ登録する（未登録のみ）。グロスありは語生成、グロスなしは決定的合成語を使い、いずれも `provisional` で入れる
4. `ordered_terms` を統語規則で並べ、訳文を生成する。語句は落とさない
5. `phonetic` を生成する
6. `mode_used`（`ai` / `rule` / `dictionary`）と追加語彙を返す

### 3.2 統語
1. 意味スロットは `subject / object / verb / time / location / past / negation / question / plural`
2. 言語設計の `word_order` で S/O/V を並べ、time・location は文頭に置く
3. 時制・否定・疑問・複数のマーカーは言語設計の `syntax` から取る。既定は末尾 `na` のみ

### 3.3 設計支援
1. 設定（ジャンル、トーン、制約等）を受け取る
2. OpenAI互換APIへ設計推論を委譲する
3. 失敗時はfallback設計を返す
4. 見直し要求で改訂案を返す
5. 適用操作で設計を 2.3 の形式に正規化・検証して永続化し、以後の語生成規則を差し替える
6. 語彙見直しの提案 `{term, current, suggested, reason}` のうち採用したものだけを改訂として辞書へ書き、旧形は別名に残す

### 3.4 発話
1. 訳文を言語設計の音節構造で分割し、IPA 近似の発音ガイドを付けて `phonetic` とする
2. 外部TTS優先でwav生成する。入力は綴りではなく発音ガイド。RIFF/WAVE 検証を通ったもののみ採用する
3. 失敗時はローカル合成wav（プレースホルダ音）を返す
4. 使用エンジンを `X-DCG-Engine` ヘッダ（MCPは `engine_used`）で返す

### 3.5 辞書の変更操作
- 確定: `provisional` → `canon`
- 却下: `provisional` エントリを削除し履歴に残す
- 改訂: `conlang` を置き換え、旧形を `aliases` に追加する
- 廃止: `status=deprecated`
- 取り消し: 直前の操作の逆操作
- いずれも履歴へ追記し、失敗時は部分更新を残さない

## 4. 認可・レート制御
- 書き込み系（登録・確定・却下・改訂・廃止・設計適用）は `Authorization: Bearer <token>` を検証する。トークンは `DCG_WRITE_TOKEN`
- 書き込み系は言語ごとに毎分の登録数上限を持つ

## 5. 可観測性
- 1リクエスト1行の JSON ログ（request id、path、`language_id`、`mode_used`、`engine_used`、追加語数、所要時間、status）
- 見出し語・訳文本文は出さない

## 6. API設計
- `specs/openapi.yaml` を正とする
- 主要エンドポイント
  - `POST /api/v1/translate/text`
  - `POST /api/v1/speech`
  - `GET/POST /api/v1/dictionary`
  - `GET /api/v1/dictionary/export`
- 全エンドポイントは `language_id` を受け取り、未指定は `default`

## 7. MCP設計
- `specs/mcp_tools.json` を正とする
- 運用・設計ツールに加え、低レベルツール（`register_term` / `derive_word` / `translate_semantics`）を検証用途で公開する
- 全ツールは引数 `language_id` を受け取り、未指定は `default`

## 8. 障害時挙動
- AI/TTS呼び出し失敗時は即時fallback
- 辞書I/O異常時はエラーを返し、部分更新を避ける
- 内容語を1つも取り出せない入力（空文字・記号のみ）は400で拒否する
- 仮登録は失敗しても正典を汚さない。確定操作のみが `canon` を変更する

## 9. 将来拡張
- 辞書のDB化（SQLite/PostgreSQL等）
- 形態素解析器の導入（ルール解析の活用語尾・複合語分割の精度向上）
- 語彙見直しの一括適用と差分プレビュー
