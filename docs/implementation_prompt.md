# 実装開始プロンプト

あなたは `dynamic-conlang-generator` の実装担当です。
以下を仕様の正として、`docs/implementation_readiness.md` の未実装項目を埋めてください。

- `docs/concept.md`
- `docs/use_cases.md`
- `docs/requirements.md`
- `docs/design.md`
- `docs/realization_options.md`（方式C: リポジトリ＋Skills＋決定的 CLI＋GitHub）
- `specs/cli.json`（CLI の契約）

## 目的
- 要求仕様 FR-01〜FR-12 と NFR-01〜NFR-06 を満たす
- 判断は Skills、決定的処理は CLI、正典化は Pull Request、履歴は git という分担を崩さない

## 実施手順
1. `docs/implementation_readiness.md` 5 章の「未」から、現在の Phase の項目を選ぶ
2. CLI の入出力を変えるときは `specs/cli.json` と `tests/test_cli.py` を同じ変更で更新する
3. 実装ごとにテストを追加し、`python -m unittest discover -s tests -p 'test_*.py'` を通す
4. 辞書を触る変更は `python -m src.autolang.cli lint --all-languages` を通す
5. 変更点・残課題・次アクションを簡潔に報告する

## 制約
- 既存の辞書ファイル（平坦 JSON を含む）を読めなくしない
- API キーはコードに書かない。環境変数と CI secrets のみ
- 語生成・照合・摩耗・借用・検証は決定的に保つ（NFR-02）
- 仕様と実装の不一致は仕様更新または実装修正で必ず解消する

## 完了条件
- テストと lint が通る
- `docs/implementation_readiness.md` 5 章の状態を更新している
