# Dynamic Conlang Generator 設計

## モジュール構成
- `src/autolang/dcg.py`
  - `DictionaryStore`: JSON辞書の読込/保存
  - `RuleSet`: 音韻置換・派生接辞定義
  - `DynamicConlangGenerator`: 語生成、登録、派生、意味構造変換
- `src/autolang/cli.py`
  - CLIエントリポイント

## データモデル

### 辞書
```json
{
  "狼": "vorak",
  "竜騎士": "Vrax-kenor"
}
```

### 意味構造入力
```json
{
  "past": true,
  "object": "wolf",
  "location": "forest",
  "verb": "see"
}
```

## 処理仕様

### 1) 語幹生成
- シード語彙（wolf, dragon, knight など）を優先利用
- 未知語は音韻変換規則で擬似語幹を生成

### 2) 新語登録
- 単語: 生成語をそのまま登録
- 複合語: 構成語を `-` で連結し先頭語をタイトルケース化

### 3) 派生語
- `clan -> in`
- `trait -> is`
- `people -> or`
- `child -> el`

### 4) 意味構造変換
- `location object verb [past]` の順で語を並べる
- `past=true` の場合は文末に `na` を付与

## テスト方針
- 辞書永続化・再利用
- 複合語生成
- 派生語生成
- 意味構造変換
