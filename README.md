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
- `docs/requirements.md`
- `docs/design.md`
- `docs/implementation_readiness.md`
- `docs/implementation_prompt.md`
- `specs/openapi.yaml`
- `specs/mcp_tools.json`

## Quick Start
```bash
python -m unittest discover -s tests -p 'test_*.py'
python -m src.autolang.web_service --host 127.0.0.1 --port 8080
python -m src.autolang.mcp_adapter --dictionary dictionary/lexicon.json
```

Web/MCP は同じ辞書を共有できます。辞書の更新は POSIX ファイルロックと
アトミック置換で同期され、読み取り時には最新の内容を取得します。
Web API のリクエスト本文は最大 1 MiB、読み取りタイムアウトは 10 秒です。
ローカル翻訳はサンプル語彙のみをサポートし、未知の語を含む入力は
不完全な翻訳を返さずエラーになります。一般の文章には AI worker を使用してください。
