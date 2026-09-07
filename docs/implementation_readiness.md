# Implementation Readiness

## 1. 実装開始条件
以下が揃っていること。
- コンセプト: `docs/concept.md`
- ユースケース: `docs/use_cases.md`
- 要求仕様: `docs/requirements.md`
- 設計仕様: `docs/design.md`
- 実現方式: `docs/realization_options.md`（方式C）
- CLI 契約: `specs/cli.json`

## 2. 実装フェーズ

### Phase 1: 契約固定
- OpenAPIとMCP仕様の不整合を解消
- レスポンススキーマの最終確認

### Phase 2: 機能実装
- 翻訳/辞書/音声/設計支援の各機能を順次実装
- fallback経路を必ず実装

### Phase 3: 品質
- ユニットテスト拡充
- 手動E2E確認（翻訳、音声、エクスポート、設計支援）

### Phase 4: 運用
- FaaS/準FaaS向け設定確認
- 環境変数、監視、ログ方針確定

### Phase 5: データ形式と CLI 核
- 言語ディレクトリ（`language.json` / `lexicon.json` / `roots.json` / `designs/` / `translations/`）、`language_id`、`default` の無効化設定、平坦 JSON からの移行
- エントリ構造（グロス・品詞・意味場・由来・状態・凍結・透過・別名・語源・欠落・導入位置・設計版）、1エントリ1行の整形保存
- 語形一意性をグロス経由生成にも適用、語形指定登録の衝突エラー
- `translate --dictionary-only`（透過→欠落→辞書→親写像の照合、統語、phonetic）
- `lint`（スキーマ・一意性・凍結差分・欠落非補完・透過・main の `provisional`・再翻訳一致）
- `export`（列・並び順・状態）、`import --dry-run`、`export-language` / `import-language`
- 契約テストを CLI の JSON 入出力に対して回す

### Phase 6: 語生成ツール
- 言語設計 JSON の全版保持、`preview`、`RuleSet` を設計から構築、`reserved_forms` の回避
- 語根ストアと意味場、組み込み意味場表
- `propose`（複合・語根派生・新語幹、語源付き、近似警告）
- `wear`、`coin-name`、`borrow`、`map`、`derive-language`
- `set-gap` / `clear-gap` / `gaps`、迂言・借用・空所・禁止の処理
- `confirm` / `reject` / `revise` / `deprecate` / `lock`、`impact`、`families`
- 音節ベースの `phonetic` と発音ガイド、TTS 入力の切替、`speech` の `engine_used`

### Phase 7: Skills
- 共通手順（設計と辞書の読み込み、CLI 呼び出し、`lint`、1操作1コミット、PR 作成）
- `conlang-design` / `conlang-translate` / `conlang-import` / `conlang-name` / `conlang-review` / `conlang-derive` / `conlang-export`
- 意味場分類・由来案・語源説明文・欠落候補・迂言案を Claude が担う手順と、CLI 単体時の OpenAI 互換フォールバック

### Phase 8: GitHub
- `lint.yml`（PR と main）、`artifacts.yml`（エクスポート・音声・辞書サイトの Pages 配信）
- ブランチ保護（必須チェック・必須レビュー）、`CODEOWNERS`、コミット規約
- 辞書サイトの静的生成（辞書・検索・語源・語族・欠落・文法要点・音声）
- 任意: `nightly.yml`

### Phase 9: 品質
- サンプルセリフ集（30文以上）と品質基準テスト
- ユースケース受け入れ確認のテスト化
- LLM 不使用時の動作確認（照合翻訳・検証・エクスポート・ローカル音声）

### Phase 10: 包装（必要時）
- CLI を MCP サーバと Web API / UI で包む。ツール名・入出力は CLI と同一
- `specs/` を包装契約として更新し、包装層が CLI と同じ結果を返すことを契約テストで検証
- 認可トークン・レート制御・構造化ログ

Phase 5 はデータ形式を決めるため他より先に行う。Phase 6 と 7 は並行できる。Phase 10 は外部連携の必要が生じた時点で着手する。各フェーズは同じ PR で `specs/` と契約テストを更新する。

## 3. 担当モデル方針

### 基本方針
- 実装担当は **Sonnet または Luna の単独担当**とする
- どちらを使う場合でも、同一の要求仕様・設計仕様で実装する

### 分担が必要な場合（例外）
- 分担は **Sonnet と Opus** で行う
- 目安
  - Sonnet: 実装速度を優先する通常機能実装
  - Opus: 高難度推論が必要な設計見直し・複雑な整合性判断

## 4. 実装時の必須チェック
- 既存テストを壊さない
- 新規機能に対応するテストを追加
- APIキーをコードへ埋め込まない
- 辞書互換性を維持する
- CLI の入出力を変えるときは `specs/` と契約テストを同じ PR で更新する

## 5. 実装状況

| 要件 | 項目 | 状態 | 検証 / 予定 |
|---|---|---|---|
| FR-01 | 言語ディレクトリ、エントリ構造、平坦 JSON の読み込みと移行、1エントリ1行の保存 | 済 | `tests/test_model.py`, `tests/test_store.py` |
| FR-01 | 登録3方式、一意性（生成の回避・語形指定のエラー・予約語形）、別名、確定・却下・改訂・廃止・凍結、一括確定・却下（導入位置）、一括登録、エクスポート（列・並び順・状態・語源ノート） | 済 | `tests/test_lexicon.py`, `tests/test_export.py`, `tests/test_cli.py` |
| FR-01 | 検索・絞込コマンド（`search`） | 済 | `tests/test_lexicon.py`, `tests/test_cli.py`, `tests/test_use_cases.py` |
| FR-01 | git コミット規約の自動化 | 済 | Skills の共通手順（`.claude/skills/conlang-*/SKILL.md`）と `docs/design.md` 2.4 |
| FR-02 | グロス生成・複合・派生・決定的合成 | 済 | `tests/test_dcg.py` |
| FR-02 | 語族優先、`propose`、設計版に従う生成規則の全項目 | 済 | `tests/test_etymology.py`, `tests/test_lexicon.py`, `tests/test_cli.py` |
| FR-03 | 意味スロット翻訳、語順（設計の `word_order`）、past/negation/question/plural マーカー | 済 | `tests/test_dcg.py` |
| FR-04 | 字種分割、複数文の1要求、解決順（透過→欠落→辞書→親写像→補完）、`--dictionary-only`、仮登録、`dry_run`、導入位置、透過語、欠落処理（迂言・空所・禁止）、翻訳履歴の記録 | 済 | `tests/test_pipeline.py`, `tests/test_cli.py` |
| FR-04 | 欠落の借用方針、語族規則での補完、意味場単位の欠落の翻訳時適用 | 済 | `tests/test_pipeline.py`, `tests/test_use_cases.py` |
| FR-05 | wav・TTS fallback・wav 検証・使用エンジン返却・声指定 | 済 | `tests/test_speech.py` |
| FR-05 | 音節 `phonetic`・発音ガイド・TTS 入力切替・欠落マーカーの休止 | 済 | `tests/test_speech.py`, `tests/test_cli.py` |
| FR-05 | CI での音声生成 | 済 | `.github/workflows/artifacts.yml` |
| FR-06 | 設計の版管理（全版保持・適用・現行版）、既定設計、正規化と検証、文法要点、ルールベース fallback の提案 | 済 | `tests/test_design.py`, `tests/test_store.py`, `tests/test_design_support.py` |
| FR-06 | プレビュー、派生規則提案、意味場・由来案・語源説明文・欠落候補の提案、見直し提案と適用 | 済 | `tests/test_design_support.py`, `tests/test_cli.py` |
| FR-07 | CLI サブコマンドと契約 `specs/cli.json` | 済 | `tests/test_cli.py` |
| FR-07 | 語生成ツール（`propose` / `coin-name` / `wear` / `borrow` / `map` / `preview` / `families`）、Skills 7本 | 済 | `tests/test_cli.py`, `.claude/skills/conlang-*/SKILL.md` |
| FR-07 | 包装（MCP / Web API） | 未 | Phase 10（外部連携が必要になった時点で `specs/cli.json` から導出する） |
| FR-08 | PR による確定・却下（`confirm` / `reject` と lint の `provisional` 検査） | 済 | `tests/test_lint.py` |
| FR-08 | 辞書サイト（Pages）、Skills での操作 | 済 | `tests/test_site.py`, `.github/workflows/artifacts.yml`, `.claude/skills/` |
| FR-09 | 言語の作成・一覧、`language_id`、`default` 無効化、言語全体の入出力（往復一致） | 済 | `tests/test_store.py`, `tests/test_cli.py` |
| FR-09 | 派生言語: 親の `canon` 語の写像（音韻対応・接辞置換）、`inherited` での仮登録、子の上書き優先、欠落の継承 | 済 | `tests/test_lexicon.py`, `tests/test_pipeline.py` |
| FR-09 | 派生規則の提案（`propose-derivation`）、継承の明示再実行（`inherit`） | 済 | `tests/test_design_support.py`, `tests/test_lexicon.py`, `tests/test_cli.py` |
| FR-10 | 翻訳履歴の保存（導入位置ごとの jsonl）、`impact`、`retranslate`、lint の再翻訳一致 | 済 | `tests/test_pipeline.py`, `tests/test_lint.py` |
| FR-10 | 履歴の検索 | 済 | `impact` と `translations/<導入位置>.jsonl`、辞書サイトの訳文ページ（`tests/test_site.py`） |
| FR-11 | 語源の記録（root / compound / map の段階）、語源ノートの出力 | 済 | `tests/test_export.py` |
| FR-11 | 語根ストアの利用、意味場派生、音象徴、命名、摩耗、借用、語族一覧、近似警告 | 済 | `tests/test_etymology.py`, `tests/test_lexicon.py`, `tests/test_cli.py` |
| FR-12 | 欠落の登録・解除・一覧、迂言・空所・禁止、派生言語への継承、`dry_run` での禁止検出 | 済 | `tests/test_lexicon.py`, `tests/test_pipeline.py`, `tests/test_cli.py` |
| FR-12 | 借用方針、意味場単位の欠落の翻訳時適用、AI 候補・迂言案 | 済 | `tests/test_pipeline.py`, `tests/test_design_support.py` |
| NFR-01 | LLM 不使用時の照合翻訳・検証・エクスポート・ローカル音声 | 済 | `tests/test_pipeline.py`, `tests/test_cli.py`, `tests/test_quality.py` |
| NFR-02 | 照合翻訳・合成語・写像・摩耗・借用・候補列の再現性 | 済 | `tests/test_etymology.py`, `tests/test_pipeline.py`, `tests/test_quality.py` |
| NFR-03 | 常駐サーバ無し。複数文は1要求 | 済 | — |
| NFR-04 | 外部 API キーの環境変数管理 | 済 | `tests/test_ai_client.py` |
| NFR-04 | ブランチ保護・CODEOWNERS、凍結差分検査（`lint --base`） | 済 | `.github/CODEOWNERS`、README の運用手順、`tests/test_lint.py` |
| NFR-05 | JSON ストア、CLI 契約の固定 | 済 | `tests/test_cli.py` |
| NFR-06 | CLI の結果 JSON、`lint.yml` の PR 要約 | 済 | `.github/workflows/lint.yml`, `.github/workflows/artifacts.yml` |
| 受入 | サンプルセリフ集・品質基準・ユースケース受け入れ確認のテスト化 | 済 | `samples/`, `tests/test_quality.py`, `tests/test_use_cases.py` |

Phase 6〜9 は完了。残るのは Phase 10（包装）のみで、外部連携の必要が生じた時点で着手する。

## 6. 継続課題

- 辞書ストアのDB実装（`DictionaryStoreProtocol` を実装して差し替え）
- ルールベース解析の語彙分割強化（形態素解析器の導入検討）
- LLM 応答のスキーマ検証（現状は必須キーのみ確認）
