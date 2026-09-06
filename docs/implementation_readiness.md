# Implementation Readiness

## 1. 実装開始条件
以下が揃っていること。
- コンセプト: `docs/concept.md`
- ユースケース: `docs/use_cases.md`
- 要求仕様: `docs/requirements.md`
- 設計仕様: `docs/design.md`
- 実現方式: `docs/realization_options.md`（方式C）
- 包装契約: `specs/openapi.yaml`、`specs/mcp_tools.json`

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
| FR-01 | 登録・再利用・一覧・CSV/TSV | 済 | `tests/test_dcg.py`, `tests/test_export.py` |
| FR-01 | 検索、エントリ属性、一意性（語形指定）、一括登録、変更操作、git 履歴規約、エクスポート拡張 | 未 | Phase 5, 6, 8 |
| FR-02 | グロス生成・複合・派生・決定的合成 | 済 | `tests/test_dcg.py` |
| FR-02 | 語族優先、`propose`、設計版に従う生成 | 未 | Phase 6 |
| FR-03 | 意味スロット翻訳・past | 済 | `tests/test_dcg.py` |
| FR-03 | subject・語順・否定/疑問/複数 | 未 | Phase 5 |
| FR-04 | 語句抽出・自動補完・追加語彙・`mode_used` | 済 | `tests/test_pipeline.py`, `tests/test_ai_client.py` |
| FR-04 | 複数文、解決順、`--dictionary-only`、仮登録＝PR、`dry_run`、導入位置、透過語、欠落処理、履歴記録、語族規則での補完 | 未 | Phase 5, 6, 7 |
| FR-05 | wav・TTS fallback・wav検証・使用エンジン返却・声指定 | 済 | `tests/test_speech.py` |
| FR-05 | 音節 `phonetic`・発音ガイド・TTS入力切替・透過語・欠落マーカー・CI での音声生成 | 未 | Phase 6, 8 |
| FR-06 | 提案・改訂・見直し・fallback・フェンス応答受理 | 済 | `tests/test_design_support.py` |
| FR-06 | 設計入力拡張、プレビュー、適用・全版保持、派生規則提案、意味場・由来案・語源説明文・欠落候補の提案、見直し適用、文法要点 | 未 | Phase 6, 7 |
| FR-07 | 包装層の MCP 10ツールと Web API（互換維持） | 済 | `tests/test_specs.py`, `tests/test_mcp_adapter.py`, `tests/test_web_service.py` |
| FR-07 | CLI サブコマンド群、Skills 7本、包装の CLI 同一化 | 未 | Phase 5, 6, 7, 10 |
| FR-08 | 現行 Web UI（互換維持） | 済 | `tests/test_web_service.py`, 手動E2E |
| FR-08 | 辞書サイト（Pages）、PR による確定・却下、Skills での操作 | 未 | Phase 7, 8 |
| FR-09 | 言語スコープ、`default` 無効化、言語入出力 | 未 | Phase 5 |
| FR-09 | 派生言語（欠落の継承を含む） | 未 | Phase 6 |
| FR-10 | 翻訳履歴（`translations/*.jsonl`、`impact`、再翻訳一致） | 未 | Phase 5, 6 |
| FR-11 | 語根・意味場・音象徴・命名・摩耗・借用・語源出力・近似警告 | 未 | Phase 6 |
| FR-12 | 存在しない概念の登録・解除・一覧、迂言・借用・空所・禁止 | 未 | Phase 6 |
| NFR-01 | LLM 不使用時の照合翻訳・検証・エクスポート・ローカル音声 | 未 | Phase 5, 9 |
| NFR-02 | rule モードの再現性 | 済 | `tests/test_pipeline.py` |
| NFR-02 | 照合翻訳・候補・写像・語族派生・摩耗・借用・欠落処理の再現性 | 未 | Phase 5, 6, 9 |
| NFR-03 | 常駐サーバ無し、LLM 推論の限定、複数文の集約 | 未 | Phase 7, 8 |
| NFR-04 | 外部 API キーの環境変数管理・接続先許可リスト | 済 | `tests/test_worker.py` |
| NFR-04 | ブランチ保護・CODEOWNERS・凍結差分検査、包装層の認可とレート制御 | 未 | Phase 5, 8, 10 |
| NFR-05 | ストア差し替え口・モデル設定 | 済 | `tests/test_worker.py` |
| NFR-06 | CLI の結果 JSON と PR チェック要約、包装層の構造化ログ | 未 | Phase 8, 10 |
| 受入 | サンプルセリフ集・品質基準・ユースケース受け入れ確認・語根共有率・欠落概念の非登録・LLM 停止時の動作 | 未 | Phase 9 |

## 6. 継続課題
- 辞書ストアのDB実装（`DictionaryStoreProtocol` を実装して差し替え）
- ルールベース解析の語彙分割強化（形態素解析器の導入検討）
- LLM 応答のスキーマ検証（現状は必須キーのみ確認）
