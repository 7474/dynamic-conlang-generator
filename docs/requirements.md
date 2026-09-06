# Dynamic Conlang Generator 要求仕様

## 1. 機能要件

### FR-01 辞書管理
- 日本語見出し語と架空語を永続化できること
- 登録済み語は再登録時に同一値を返すこと
- 辞書一覧を取得できること
- 辞書をCSV/TSVでエクスポートできること

### FR-02 語生成
- 英語グロスから語幹を生成できること
- 複合語を構成語から合成できること
- 派生語（clan/trait/people/child）を生成できること

### FR-03 翻訳（意味入力）
- 意味スロット入力から架空語列を生成できること
- 時制情報（past）を扱えること

### FR-04 翻訳（自然言語入力）
- 日本語文章/セリフから必要語句を抽出できること
- 未登録語彙を自動補完して辞書登録できること
- 補完後の訳文を返せること
- 処理結果に追加語彙一覧を含めること

### FR-05 発話
- 訳文の音韻表現（phonetic）を返せること
- wav音声を返せること
- 外部TTS不達時はローカル音声生成で継続できること

### FR-06 AI支援（設計/見直し）
- 初期言語設計を設定入力から提案できること
- 言語設計の改訂案を生成できること
- 語句/語形変化の見直し提案を生成できること
- OpenAI互換APIを利用できること
- AI失敗時にローカルフォールバックを返せること

### FR-07 MCP運用機能
- 以下ツールを提供すること
  - `dcg.translate_text`
  - `dcg.synthesize_speech`
  - `dcg.design_initial_language`
  - `dcg.revise_language_design`
  - `dcg.review_lexicon_changes`
  - `dcg.list_dictionary`
  - `dcg.export_dictionary`

### FR-08 Web API/UI
- Web APIでFR-01〜FR-06を操作できること
- Web UIで翻訳入力・辞書閲覧・音声再生・エクスポートを行えること

## 2. 非機能要件

### NFR-01 可用性
- AI機能失敗時も翻訳/発話の最低機能を維持する

### NFR-02 再現性
- 同一入力・同一辞書状態で同一出力を返す

### NFR-03 コスト
- FaaS/準FaaSでscale-to-zero運用可能な構成を優先する
- AI/TTS呼び出しは必要時のみ実行する

### NFR-04 セキュリティ
- APIキーは環境変数で管理する
- 辞書データやログに機密情報を保持しない

### NFR-05 拡張性
- 辞書ストアをJSONから外部DBへ差し替え可能な構造を維持する
- モデル切替（OpenAI互換先）を設定で変更可能とする

## 3. 受け入れ基準
- テストが成功すること（`python -m unittest discover -s tests -p 'test_*.py'`）
- 翻訳APIが不足語彙補完を行うこと
- 音声APIがwavを返すこと
- MCPの設計支援ツールが結果を返すこと（AI不可時はfallback）
- 辞書UIとCSV/TSVエクスポートが機能すること
