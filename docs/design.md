# Dynamic Conlang Generator 設計（簡潔版）

## モジュール
- `dcg.py`: 辞書管理、語生成、派生語、意味翻訳
- `pipeline.py`: 文章入力→語句抽出→不足語彙補完→翻訳
- `ai_client.py`: OpenAI互換の語句抽出
- `design_support.py`: 初期設計・設計見直し・語句見直し支援
- `speech.py`: phonetic と wav 生成
- `mcp_adapter.py`: MCPツール入口
- `web_service.py`: API/UI入口

## フロー
1. 文章を解析して必要語句を抽出
2. 未登録語を生成して辞書登録
3. 架空言語訳文を生成
4. phonetic と wav を生成

## MCPツール
- `dcg.translate_text`
- `dcg.synthesize_speech`
- `dcg.design_initial_language`
- `dcg.revise_language_design`
- `dcg.review_lexicon_changes`
- `dcg.list_dictionary`
- `dcg.export_dictionary`

## 失敗時
- AI失敗時はルールベースへフォールバックする。
