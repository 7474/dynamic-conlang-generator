# Dynamic Conlang Generator 設計（簡潔版）

## 主要関心事と担当モジュール
- 語彙整合性: `dcg.py`
- 翻訳運用性: `pipeline.py`, `ai_client.py`
- 発話可能性: `speech.py`
- AI支援: `design_support.py`
- サービス操作性: `mcp_adapter.py`, `web_service.py`, `export.py`
- 低コスト運用: フォールバック実装 + FaaS前提運用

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
