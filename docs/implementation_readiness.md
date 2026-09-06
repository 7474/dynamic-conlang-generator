# Implementation Readiness

## 1. 実装開始条件
以下が揃っていること。
- コンセプト: `docs/concept.md`
- 要求仕様: `docs/requirements.md`
- 設計仕様: `docs/design.md`
- API仕様: `specs/openapi.yaml`
- MCP仕様: `specs/mcp_tools.json`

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

### Phase 5: 契約の土台
- 言語スコープ `language_id` を全 API/MCP に追加。既定 `default`、既存辞書を `default` として読む
- 辞書エントリ構造（グロス・品詞・由来・状態・設計版）と平坦JSONからの移行、履歴ログ
- 語形一意性をグロス経由生成にも適用

### Phase 6: 正典運用
- 仮登録（`provisional`）と `dry_run`、確定・却下の API/MCP/UI
- 改訂・廃止・別名の操作と `review_lexicon` 提案の適用
- 書き込み系の認可トークンとレート制御

### Phase 7: 言語品質
- 言語設計の適用・永続化、`RuleSet` を設計から構築、設計版の記録
- 最小統語（語順・主語・否定・疑問・複数）
- 音節ベースの `phonetic` と発音ガイド、TTS入力の切替

### Phase 8: 運用
- 未登録語が無ければ AI を呼ばない
- 構造化ログと fallback 率の集計
- サンプルセリフ集と品質基準テスト

Phase 5 は契約に影響するため他より先に行う。各フェーズは実装と同じ PR で `specs/` を更新する。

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

## 5. 実装状況

| 要件 | 項目 | 状態 | 検証 |
|---|---|---|---|
| FR-01 | 登録・再利用・一覧・CSV/TSV | 済 | `tests/test_dcg.py`, `tests/test_export.py` |
| FR-01 | エントリ構造・一意性・改訂/廃止/別名・履歴 | 未 | Phase 5, 6 |
| FR-02 | グロス生成・複合・派生・決定的合成 | 済 | `tests/test_dcg.py` |
| FR-03 | 意味スロット翻訳・past | 済 | `tests/test_dcg.py` |
| FR-03 | subject・語順・否定/疑問/複数 | 未 | Phase 7 |
| FR-04 | 語句抽出・自動補完・追加語彙・`mode_used` | 済 | `tests/test_pipeline.py`, `tests/test_ai_client.py` |
| FR-04 | 仮登録・`dry_run`・確定、既登録時のAI回避 | 未 | Phase 6, 8 |
| FR-05 | wav・TTS fallback・wav検証・使用エンジン返却 | 済 | `tests/test_speech.py` |
| FR-05 | 音節 `phonetic`・発音ガイド・TTS入力切替 | 未 | Phase 7 |
| FR-06 | 提案・改訂・見直し・fallback・フェンス応答受理 | 済 | `tests/test_design_support.py` |
| FR-06 | 設計の適用・版・見直し提案の適用 | 未 | Phase 6, 7 |
| FR-07 | 10ツール | 済 | `tests/test_specs.py`, `tests/test_mcp_adapter.py` |
| FR-07 | 確定/改訂/廃止・設計適用ツール | 未 | Phase 6, 7 |
| FR-08 | API・UI（翻訳→再生→辞書確認） | 済 | `tests/test_web_service.py`, 手動E2E |
| FR-08 | UIでの仮登録確定・却下 | 未 | Phase 6 |
| FR-09 | 言語スコープ | 未 | Phase 5 |
| NFR-02 | rule モードの再現性 | 済 | `tests/test_pipeline.py` |
| NFR-04 | キーの環境変数管理・接続先許可リスト | 済 | `tests/test_worker.py` |
| NFR-04 | 書き込み認可・レート制御 | 未 | Phase 6 |
| NFR-05 | ストア差し替え口・モデル設定 | 済 | `tests/test_worker.py` |
| NFR-06 | 可観測性 | 未 | Phase 8 |
| 受入 | サンプルセリフ集と品質基準 | 未 | Phase 8 |

## 6. 継続課題
- 辞書ストアのDB実装（`DictionaryStoreProtocol` を実装して差し替え）
- ルールベース解析の語彙分割強化（形態素解析器の導入検討）
- AI応答のスキーマ検証（現状は必須キーのみ確認）
