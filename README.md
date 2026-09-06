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
