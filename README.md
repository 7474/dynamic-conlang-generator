# dynamic-conlang-generator

架空言語を運用生成するための実験・実装リポジトリです。

## Repository Scope
- DCG のコンセプト/要件/設計
- Web API / MCP / UI 実装
- 辞書エクスポート・音声機能
- テスト

## Documents
- `docs/concept.md`
- `docs/key_concerns.md`
- `docs/use_cases.md`
- `docs/requirements.md`
- `docs/design.md`
- `docs/implementation_readiness.md`
- `docs/implementation_prompt.md`
- `docs/spec_review.md`（仕様レビューと見直し項目）
- `docs/realization_options.md`（実現方式の比較: コアシステム / Skills＋CLI＋GitHub）
- `specs/openapi.yaml`
- `specs/mcp_tools.json`

## Quick Start
```bash
python -m unittest discover -s tests -p 'test_*.py'
python -m src.autolang.web_service --host 127.0.0.1 --port 8080
python -m src.autolang.mcp_adapter --dictionary dictionary/lexicon.json
python -m src.autolang.cli translate-text 昨日森で狼を見た
```

## 動作の要点
- Web/MCP は同じ辞書を共有します。更新は POSIX ファイルロックとアトミック置換で
  同期され、読み取り時には最新の内容を取得します。
- 翻訳は未登録語を自動的に辞書へ登録し、`added_terms` に列挙します。
  AI worker が使えない場合は字種ベースのルール解析へフォールバックし、
  内容語を落とさずに訳文を返します（`mode_used` が `rule` になります）。
- 合成語は見出し語から決定的に生成されるため、同じ入力・同じ辞書状態なら
  常に同じ訳文になります。
- 音声は外部TTSを優先し、失敗時や wav 以外が返った場合はローカル合成へ切り替えます。
  実際に使ったエンジンは `X-DCG-Engine` ヘッダ（MCPは `engine_used`）で分かります。
- Web API のリクエスト本文は最大 1 MiB、読み取りタイムアウトは 10 秒です。
- 内容語を取り出せない入力（空文字・記号のみ）は 400 を返します。

## 設定（環境変数）
| 変数 | 用途 |
|---|---|
| `OPENAI_API_KEY` | 既定のAPIキー |
| `DCG_API_BASE` | OpenAI互換エンドポイントの既定値 |
| `DCG_API_KEY_ENV` | APIキーを読む環境変数名の既定値 |
| `DCG_ALLOWED_API_BASES` | リクエストで指定を許すエンドポイント（カンマ区切り） |
| `DCG_ALLOWED_API_KEY_ENVS` | リクエストで指定を許すキー変数名（カンマ区切り） |
| `DCG_MODEL` / `DCG_TTS_MODEL` / `DCG_TTS_VOICE` | 既定モデル・音声 |

リクエストの `worker.api_base` / `worker.api_key_env` は上記で許可した値のみ採用され、
それ以外は既定値へ戻されます（APIキーの流出防止）。

## テスト
`tests/test_specs.py` の OpenAPI 整合テストのみ PyYAML を使い、未導入の環境では
自動的に skip されます。それ以外は標準ライブラリだけで動作します。
