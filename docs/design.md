# Dynamic Conlang Generator 設計

## モジュール構成
- `src/autolang/dcg.py`
  - 辞書保存、語生成、派生語、意味構造翻訳
- `src/autolang/pipeline.py`
  - 日本語テキスト解決（語彙抽出・不足語彙補完・訳文生成）
- `src/autolang/ai_client.py`
  - OpenAI互換APIによる語彙/意味抽出
- `src/autolang/speech.py`
  - 音韻表現生成、音声wav生成（OpenAI互換TTS + ローカルフォールバック）
- `src/autolang/worker.py`
  - ワーカーモデル委譲設定（provider/model/tts_model/api_base）
- `src/autolang/design_support.py`
  - 初期構成設計・設計改訂・語句/語形見直しのAI支援
- `src/autolang/development_delegate.py`
  - 開発タスクを sonnet/luna へ委譲するためのパケット生成
- `src/autolang/web_service.py`
  - Web API/UI
- `src/autolang/mcp_adapter.py`
  - MCPツールインターフェース

## 主要フロー

### 1) 日本語文章翻訳（不足語彙補完あり）
1. `translate_text` へ日本語文を入力
   - `worker` パラメータで委譲先モデルを指定可能
2. Resolver が `required_terms`, `ordered_terms`, `semantics` を返す
   - 優先: OpenAI互換API
   - 失敗時: ルールベース
3. `required_terms` を辞書登録（未登録のみ追加）
4. `ordered_terms` に従って架空語列を生成
5. 音韻表現を付与して返却

### 2) 音声生成
1. 訳文を受け取り wav 生成
2. OpenAI互換TTSを優先
3. 失敗時はローカル合成音へフォールバック

## API
- `POST /api/v1/translate/text`
  - 入力: `{ "text": "...", "mode": "auto|ai|rule|worker", "worker": {...} }`
  - 出力: `{ translation, phonetic, added_terms, mode_used }`
- `POST /api/v1/speech`
  - 入力: `{ "text": "...", "engine": "auto|openai|local|worker", "worker": {...} }`
  - 出力: `audio/wav`

## MCPツール
- `dcg.translate_text`
- `dcg.synthesize_speech`
- `dcg.delegate_development_task`
- `dcg.design_initial_language`
- `dcg.revise_language_design`
- `dcg.review_lexicon_changes`
- 既存辞書関連ツール群

## FaaS最小コスト方針
- ステートレスHTTP + JSON辞書（将来は外部KV/DB）
- 低トラフィック時はscale-to-zero前提
- AI/TTS呼び出しは必要時のみ
