# autolang

`autolang` は、物語制作に合わせて語彙を段階的に成長させる人工言語生成ツール群を扱うリポジトリです。

## Repository Scope
- Dynamic Conlang Generator (DCG) のコンセプト・要件・設計ドキュメント
- 最小実装（辞書成長・語生成・派生語生成・意味構造入力処理）
- 実装検証用テスト

## Documents
- `/home/runner/work/autolang/autolang/docs/concept.md`
- `/home/runner/work/autolang/autolang/docs/requirements.md`
- `/home/runner/work/autolang/autolang/docs/design.md`

## Quick Start
```bash
cd /home/runner/work/autolang/autolang
python -m unittest discover -s tests -p 'test_*.py'
```
