# Dynamic Conlang Generator 設計仕様

## 1. システム構成

### 1.1 モジュール
- `src/autolang/dcg.py`
  - 辞書永続化、語生成、派生語生成、意味翻訳
- `src/autolang/pipeline.py`
  - 自然言語入力の語句抽出、辞書補完、訳文生成
- `src/autolang/ai_client.py`
  - OpenAI互換APIによる語句抽出
- `src/autolang/design_support.py`
  - 初期設計提案、設計改訂、語彙見直し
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

### 1.2 外部依存
- OpenAI互換API（任意利用）
- 標準ライブラリHTTP実装

## 2. データモデル

### 2.1 辞書
```json
{
  "狼": "vorak",
  "竜騎士": "Vrax-kenor"
}
```

### 2.2 翻訳結果
```json
{
  "source_text": "昨日森で狼を見た",
  "translation": "nava sylva vorak mir na",
  "phonetic": "n.a.v.a | s.y.l.v.a | v.o.r.a.k | m.i.r | n.a",
  "added_terms": [{"term":"狼","conlang":"vorak"}],
  "mode_used": "ai|rule"
}
```

## 3. 処理フロー

### 3.1 自然言語翻訳
1. 入力文を resolver で解析
2. `required_terms` を辞書へ登録（未登録のみ）
3. `ordered_terms` に従って訳文生成
4. `phonetic` を生成
5. 必要に応じて音声生成APIを呼び出し

### 3.2 設計支援
1. 設定（ジャンル、トーン、制約等）を受け取る
2. OpenAI互換APIへ設計推論を委譲
3. 失敗時はfallback設計を返す
4. 見直し要求で改訂案を返す

### 3.3 発話
1. 訳文を音韻表現に変換
2. 外部TTS優先でwav生成
3. 失敗時はローカル合成wavを返す

## 4. API設計
- `specs/openapi.yaml` を正とする
- 主要エンドポイント
  - `POST /api/v1/translate/text`
  - `POST /api/v1/speech`
  - `GET/POST /api/v1/dictionary`
  - `GET /api/v1/dictionary/export`

## 5. MCP設計
- `specs/mcp_tools.json` を正とする
- ツールはサービス運用機能のみ公開

## 6. 障害時挙動
- AI/TTS呼び出し失敗時は即時fallback
- 辞書I/O異常時はエラーを返し、部分更新を避ける

## 7. 将来拡張
- 辞書のDB化（SQLite/PostgreSQL等）
- ユーザー/作品単位の辞書分離
- 監査ログ、メトリクス、レート制御の追加
