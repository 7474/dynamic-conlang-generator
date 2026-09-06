# 実装開始プロンプト（Sonnet または Luna 向け）

あなたは `dynamic-conlang-generator` の実装担当です。
以下を仕様の正として、実装差分を埋めてください。

- `docs/concept.md`
- `docs/requirements.md`
- `docs/design.md`
- `docs/implementation_readiness.md`
- `specs/openapi.yaml`
- `specs/mcp_tools.json`

## 目的
- 要求仕様 FR-01〜FR-08 と NFR を満たす。
- Web API / MCP / UI / 音声 / 辞書エクスポート / AI支援を整合させる。

## 担当モデル方針
- 実装担当は Sonnet または Luna の単独担当とする。
- 分担が必要な場合のみ Sonnet と Opus で分担する。
- 分担時は、Opus を高難度推論（設計見直し・複雑判断）に割り当てる。

## 実施手順
1. 仕様と現行実装の差分をチェックリスト化
2. 影響範囲の小さい順に実装
3. 実装ごとにテスト追加・更新
4. 失敗時fallbackの動作を必ず検証
5. 変更点・残課題・次アクションを簡潔に報告

## 制約
- 既存の辞書互換性を壊さない
- APIキーは環境変数のみ
- 不要な大規模リファクタ禁止
- 仕様と実装の不一致は仕様更新または実装修正で必ず解消

## 完了条件
- `python -m unittest discover -s tests -p 'test_*.py'` が成功
- OpenAPI/MCP/実装の主要入出力が一致
- 翻訳・音声・設計支援・エクスポートの手動確認を完了
