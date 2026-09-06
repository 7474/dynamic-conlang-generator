# dynamic-conlang-generator

架空言語を運用生成するための実験・実装リポジトリです。

## Repository Scope
- DCG の要件/設計
- Web API / MCP / UI 実装
- 辞書エクスポート・音声機能
- テスト

## Documents
- `/home/runner/work/dynamic-conlang-generator/dynamic-conlang-generator/docs/key_concerns.md`
- `/home/runner/work/dynamic-conlang-generator/dynamic-conlang-generator/docs/requirements.md`
- `/home/runner/work/dynamic-conlang-generator/dynamic-conlang-generator/docs/design.md`
- `/home/runner/work/dynamic-conlang-generator/dynamic-conlang-generator/docs/implementation_readiness.md`
- `/home/runner/work/dynamic-conlang-generator/dynamic-conlang-generator/specs/openapi.yaml`
- `/home/runner/work/dynamic-conlang-generator/dynamic-conlang-generator/specs/mcp_tools.json`

## Quick Start
```bash
cd /home/runner/work/dynamic-conlang-generator/dynamic-conlang-generator
python -m unittest discover -s tests -p 'test_*.py'
python -m src.autolang.web_service --host 127.0.0.1 --port 8080
```
