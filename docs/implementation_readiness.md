# Implementation Readiness (Sonnet/Luna 前提)

## 目的
本ドキュメントは、DCG を **Webサービスとして運用**し、
- AI からは MCP 経由で操作
- 人間は Web UI で操作
- 辞書閲覧と表形式エクスポートを提供
するための、実装前準備を固定化する。

## スコープ
- API 契約の固定（OpenAPI）
- MCP ツール契約の固定
- 最小ホスティング可能なサーバ土台
- 辞書UIの最小画面
- CSV/TSV エクスポート

## Sonnet/Luna での実装分担想定
- Sonnet: 仕様駆動実装（API/MCP/テスト）
- Luna: UI 反復改善・運用改善・軽量リファクタ

## 実装フェーズ（推奨PR分割）
1. **PR-A (docs/spec)**
   - `docs/implementation_readiness.md`
   - `specs/openapi.yaml`
   - `specs/mcp_tools.json`
2. **PR-B (foundation code)**
   - Web サービス土台
   - MCP アダプタ
   - Export 実装
   - テスト
3. **PR-C (UI enhancement)**
   - フィルタ/ページング/編集導線
   - UX 改善

## 受け入れ条件
- `/health` が 200 を返す
- `/api/v1/dictionary` が JSON 配列を返す
- `/api/v1/dictionary/export?format=csv|tsv` が表形式を返す
- MCP ツール `dcg.*` で register / derive / translate / list / export が呼べる
- `/` に辞書一覧 UI が表示される
