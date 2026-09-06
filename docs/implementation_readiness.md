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

| 項目 | 状態 | 検証 |
|---|---|---|
| OpenAPIと実装レスポンスの整合 | 済 | `tests/test_specs.py` |
| MCPツール入出力の整合 | 済 | `tests/test_specs.py`, `tests/test_mcp_adapter.py` |
| 未登録語の自動補完 | 済 | `tests/test_pipeline.py` |
| 設計支援の入出力安定化 | 済 | `tests/test_design_support.py` |
| UIの翻訳→再生→辞書確認の導線 | 済 | 手動E2E |

## 6. 次にやること
- 辞書ストアのDB実装（`DictionaryStoreProtocol` を実装して差し替え）
- ルールベース解析の語彙分割強化（形態素解析器の導入検討）
- AI応答のスキーマ検証（現状は必須キーのみ確認）
- FaaS向けデプロイ設定とメトリクス/監視の追加
