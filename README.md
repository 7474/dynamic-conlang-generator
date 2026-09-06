# dynamic-conlang-generator

物語制作で使う架空言語を、辞書として育てながら運用するためのリポジトリです。

実現方式は「リポジトリ＋Claude Skills＋決定的 CLI＋GitHub」（`docs/realization_options.md` 方式C）。
辞書は JSON でこのリポジトリに置き、判断は Skills と人が、決定的な処理は CLI が、正典化は Pull Request が担います。

## Documents
- `docs/concept.md` コンセプトと基本方針
- `docs/key_concerns.md` 主要関心事
- `docs/use_cases.md` 運用ユースケースと要件トレース
- `docs/requirements.md` 要求仕様
- `docs/design.md` 設計仕様
- `docs/realization_options.md` 実現方式の比較と決定
- `docs/implementation_readiness.md` 実装フェーズと実装状況
- `docs/implementation_prompt.md` 実装セッション開始用プロンプト
- `docs/spec_review.md` 仕様レビューと改訂の記録
- `specs/cli.json` CLI の契約（コマンド・引数・出力キー）

## Quick Start
```bash
python -m unittest discover -s tests -p 'test_*.py'

# 言語を作る（既存の平坦な dictionary/lexicon.json は default 言語として読めます）
python -m src.autolang.cli create-language --id default

# 台詞を翻訳する。未登録語は provisional で登録され、翻訳履歴に残る
python -m src.autolang.cli translate "昨日森で狼を見た" --introduced-in 第1話

# 既登録語だけで決定的に訳す（LLM も補完も使わない）
python -m src.autolang.cli translate "昨日森で狼を見た" --dictionary-only --no-record

# 仮登録を話単位で確定し、不変条件を検証する
python -m src.autolang.cli confirm --introduced-in 第1話
python -m src.autolang.cli lint

# 出力
python -m src.autolang.cli export --format tsv --columns term,conlang,gloss,etymology
python -m src.autolang.cli gaps
```

全コマンドは JSON を1つ出力します。終了コードは 0 成功、1 エラー（`{"error": ...}`）、2 lint エラー。
一覧は `specs/cli.json` と `python -m src.autolang.cli --help`。

## 辞書の配置
```
dictionary/<language_id>/
  language.json          言語の情報（親言語・派生規則・現行設計版）
  lexicon.json           辞書。1エントリ1行
  roots.json             語根
  designs/<version>.json 言語設計（全版を保持）
  translations/<導入位置>.jsonl 翻訳履歴
```

## 運用の流れ
1. 作業ブランチで Skills または CLI が翻訳・登録し、新語は `provisional` で入る
2. `lint --allow-provisional` を通して Pull Request を開く
3. レビューで確認し、`confirm --introduced-in <話>` を経てマージする。main に `provisional` は残さない（CI の `lint` が検出）
4. 語の改訂は `revise`。旧形は別名に残り、影響する翻訳履歴は `retranslate` で更新する
5. 巻き戻しは `git revert`

## 設定（環境変数）
| 変数 | 用途 |
|---|---|
| `DCG_ROOT` / `DCG_LANGUAGE` | `--root` / `--language` の既定値 |
| `DCG_REQUIRE_LANGUAGE_ID` | `1` で `default` 言語を無効化し `--language` を必須にする |
| `OPENAI_API_KEY`, `DCG_API_BASE`, `DCG_API_KEY_ENV`, `DCG_MODEL` | CLI 単体・CI で OpenAI 互換 LLM を使うときの接続先 |
| `DCG_TTS_API_BASE`, `DCG_TTS_API_KEY_ENV`, `DCG_TTS_MODEL`, `DCG_TTS_VOICE` | 外部 TTS。未設定時はローカル合成音 |

Skills を Claude Code で実行するときは Claude 自身が推論を担うため、LLM のキーは不要です。
