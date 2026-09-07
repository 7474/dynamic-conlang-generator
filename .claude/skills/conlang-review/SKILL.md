---
name: conlang-review
description: 育った辞書の中から似すぎた語・発音しにくい語を絞り込み、影響件数と語根波及を確認したうえで改訂（旧形は別名に残す）を適用するときに使う。
---

## 使いどころ
UC-05（語彙の見直し）で使う。

## 前提の読み込み
- `dictionary/<language_id>/language.json` と現行版 `designs/<version>.json`
- `dictionary/<language_id>/lexicon.json`（`locked` フラグ、`status`、語族）
- `dictionary/<language_id>/roots.json`（同じ語根を持つ語の一覧を出すため）

## 手順
1. 見直し対象を品詞・導入位置・状態・語族で絞り込む。CLI の見直し提案を出発点にしてよい:
   `python -m src.autolang.cli --root dictionary --language <language_id> review --pos noun --field beast --status canon --limit 50`
   出力の `suggestions`（`{term, current, suggested, reason}`）と `mode_used` を確認する
2. Claude が対象語を精査し、似すぎた語・発音しにくい語について提案を練り直す（`review` の提案をそのまま使ってもよいし、Claude が独自に `{term, current, suggested, reason}` を組み立ててもよい）
3. 提案ごとに影響を確認する:
   `python -m src.autolang.cli --root dictionary --language <language_id> impact <term>`
   影響件数（`impact`）と同じ語根を持つ語一覧（`same_root`）を見て、語族全体への波及も考慮する。`locked` の語は対象から外れる（`apply-review` が自動で除外する）
4. 採用した提案だけを1件ずつ JSON ファイル（`[{"term": ..., "current": ..., "suggested": ..., "reason": ...}]`）にまとめ、まず `--dry-run` で確認する:
   `python -m src.autolang.cli --root dictionary --language <language_id> apply-review /tmp/review_狼.json --dry-run`
   `applied`/`skipped` を確認する
5. 問題なければ適用する（`--dry-run` を外す）。旧形は別名（`aliases`）に残り、旧形での検索は引き続き当たる:
   `python -m src.autolang.cli --root dictionary --language <language_id> apply-review /tmp/review_狼.json`
6. 印刷済みの巻で使った語は見直し対象から外し、必要なら先に凍結する:
   `python -m src.autolang.cli --root dictionary --language <language_id> lock <term>`

## Claude が担う判断
- 似すぎた語・発音しにくい語の抽出とその理由（`reason`）
- 影響件数・語根波及を踏まえた採否の判断
- `review` コマンドの提案をそのまま使うか、独自に精査し直すかの判断

## CLI 単体で動かすとき
Skill 実行時は Claude が見直し案を作る（`review` の提案を土台にしてよい）。CLI 単体・CI では `src/autolang/design_support.py` の `propose_review`（既存 `review_lexicon` 相当）が `ai_client.py` の OpenAI 互換経路を1回呼ぶ。失敗時はルールベースの fallback（編集距離が近い語・発音しにくい連続子音の指摘など）に切り替わる。`mode_used` で判別できる。

## 書き込みとコミット
1. 作業ブランチを切る
2. `python -m src.autolang.cli --root dictionary --language <language_id> lint --allow-provisional` を通す
3. 提案は1件ずつ適用し、1 操作 1 コミット。件名 `dcg(<language_id>): revise <term>`（`apply-review` の効果は `revise` と同じ改訂操作のため）
4. PR を開く。**マージはしない**

## PR 本文に書くこと
- 追加語: 該当なし（改訂のため新語は生まれない）
- 欠落: 該当なし
- 警告: `apply-review` の `skipped`（`locked` のため見送った語など）
- 影響件数: 各改訂語の `impact` 件数と `same_root` の一覧
