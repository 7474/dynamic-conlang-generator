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
- `.claude/skills/conlang-*/SKILL.md` Skills の手順書（起案・翻訳・一括登録・命名・見直し・派生・設定資料）
- `samples/` 品質基準とユースケーステストが使うサンプル（セリフ集・基本語彙・設計・欠落・命名）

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

# 語を作る。候補を見てから選ぶ（登録は --register を付けたときだけ）
python -m src.autolang.cli propose 魔導鎧 magic armor --n 3
python -m src.autolang.cli coin-name place --origin "灰の森にある村" --parts "ash;forest"

# 出力
python -m src.autolang.cli export --format tsv --columns term,conlang,gloss,etymology
python -m src.autolang.cli families
python -m src.autolang.cli gaps
python -m src.autolang.cli site --all-languages --out _site

# 訳文の音声を作ってサイトから再生できるようにする（CI と同じ手順）
python -m src.autolang.cli speech "nava sylva vorak mir na" --out _site/default/speech/tr-000001.wav
python -m src.autolang.cli site --all-languages --out _site --audio-dir _site
```

全コマンドは JSON を1つ出力します。終了コードは 0 成功、1 エラー（`{"error": ...}`）、2 lint エラー。
一覧は `specs/cli.json` と `python -m src.autolang.cli --help`。

## コマンドの分類
| 用途 | コマンド |
|---|---|
| 検証 | `lint` |
| 翻訳・音声 | `translate` / `retranslate` / `speech` |
| 語生成 | `propose` / `coin-name` / `wear` / `borrow` / `map` / `preview` / `families` |
| 辞書 | `register` / `import` / `export` / `search` / `impact` / `gaps` / `set-gap` / `clear-gap` / `confirm` / `reject` / `revise` / `deprecate` / `lock` / `alias` |
| 設計 | `design` / `apply-design` / `grammar` / `review` / `apply-review` / `propose-derivation` |
| 言語 | `list-languages` / `create-language` / `derive-language` / `inherit` / `export-language` / `import-language` |
| 公開 | `site` |
| 低レベル（検証・デバッグ） | `derive` / `translate-semantics` / `analyze` |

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

判断（意味場の分類・由来案・語源説明文・欠落候補・迂言案）は Skills を実行する Claude が担い、
決定的な処理は CLI が担います。Skills は `.claude/skills/conlang-*/SKILL.md` にあります。

## GitHub Actions
| ワークフロー | 契機 | 内容 |
|---|---|---|
| `lint.yml` | PR、main への push | ユニットテストと `dcg lint`。要約を PR のチェックに出す |
| `artifacts.yml` | main への push | エクスポート・語源ノート・語族・欠落・変更訳文の音声を成果物にし、辞書サイトを Pages へ配信 |
| `nightly.yml` | schedule | 未翻訳の台詞を翻訳して PR を開く。既定で無効（有効化はリポジトリ変数 `DCG_NIGHTLY=1`） |

## main のブランチ保護
辞書への書き込みは Pull Request 経由に限ります（NFR-04）。リポジトリの
Settings → Branches → Add branch ruleset で `main` に次を設定してください。

1. **Require a pull request before merging** を有効にし、**Required approvals** を 1 以上にする
2. **Require review from Code Owners** を有効にする（`.github/CODEOWNERS` が設計・辞書・仕様・ワークフローを担当者に割り当てます）
3. **Require status checks to pass before merging** を有効にし、必須チェックに `test-and-lint`（`lint.yml`）を選ぶ
4. **Require branches to be up to date before merging** を有効にする
5. **Block force pushes** を有効にする

Pages を使うには Settings → Pages の Source を **GitHub Actions** にします。

## 設定（環境変数）
| 変数 | 用途 |
|---|---|
| `DCG_ROOT` / `DCG_LANGUAGE` | `--root` / `--language` の既定値 |
| `DCG_REQUIRE_LANGUAGE_ID` | `1` で `default` 言語を無効化し `--language` を必須にする |
| `OPENAI_API_KEY`, `DCG_API_BASE`, `DCG_API_KEY_ENV`, `DCG_MODEL` | CLI 単体・CI で OpenAI 互換 LLM を使うときの接続先 |
| `DCG_TTS_API_BASE`, `DCG_TTS_API_KEY_ENV`, `DCG_TTS_MODEL`, `DCG_TTS_VOICE` | 外部 TTS。未設定時はローカル合成音 |
| `DCG_ALLOW_PROVISIONAL_ON_MAIN` | `1` で main 上の `provisional` を lint の警告に格下げする |

Skills を Claude Code で実行するときは Claude 自身が推論を担うため、LLM のキーは不要です。
LLM も外部 TTS も無い状態で、照合翻訳・検証・エクスポート・ローカル音声・語生成は全て動きます（NFR-01）。
