# Implementation Readiness (Sonnet/Luna 前提)

## 追加要求の反映
- 日本語文章/セリフ入力から必要語句を自動解決
- 不足語彙を補完したうえで架空言語に翻訳
- 発話可能な音（phonetic）と再生可能音声（wav）を提供
- 生成AI（OpenAI互換API）を前提に、失敗時フォールバックを実装
- FaaS/準FaaSで最小コスト運用
- ワーカーモデル委譲（workerパラメータでモデル選択）を可能にする
- ワーカー委譲はサービス運用上の推論切替（sonnet/luna相当）として扱う
- 初期言語設計・設計修正・語句/語形見直しを生成AI支援で行えるようにする

## 実装済み準備
- Web API: 翻訳、辞書、エクスポート、音声生成
- MCPアダプタ: translate_text / synthesize_speech 追加
- UI: 文章入力→翻訳→音声再生導線
- OpenAPI/MCP仕様更新済み

## 次段階（Sonnet/Luna）
1. Sonnet
   - LLMプロンプト改善（語彙抽出精度向上）
   - 複文/会話文のコンテキスト解決
2. Luna
   - UI改善（履歴、編集、再生キュー）
   - 低コスト運用チューニング（キャッシュ、レート制御）
