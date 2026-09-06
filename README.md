# autolang

`autolang` は、物語制作に合わせて語彙を段階的に成長させる人工言語生成ツール群を扱うリポジトリです。

## Repository Scope
- Dynamic Conlang Generator (DCG) のコンセプト・要件・設計ドキュメント
- Web サービス化に向けた実装土台（API/MCP/UI/Export）
- 実装検証用テスト

## Documents
- `/home/runner/work/autolang/autolang/docs/concept.md`
- `/home/runner/work/autolang/autolang/docs/requirements.md`
- `/home/runner/work/autolang/autolang/docs/design.md`
- `/home/runner/work/autolang/autolang/docs/implementation_readiness.md`
- `/home/runner/work/autolang/autolang/specs/openapi.yaml`
- `/home/runner/work/autolang/autolang/specs/mcp_tools.json`

## Quick Start
```bash
cd /home/runner/work/autolang/autolang
python -m unittest discover -s tests -p 'test_*.py'
python -m src.autolang.web_service --host 127.0.0.1 --port 8080
```
