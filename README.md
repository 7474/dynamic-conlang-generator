# dynamic-conlang-generator (`dcg`)

物語制作で使う架空言語を、JSON 辞書として育てながら運用するための決定的 CLI・静的サイト生成ツールです。

- **依存ゼロ・オフライン完結**: Python 3.10+ の標準ライブラリのみで動作。外部 LLM や TTS の API キーが無くても、辞書管理・照合翻訳・語生成・語源追跡・整合性検証（`lint`）・ローカル音声合成・静的辞書サイト生成がすべて動きます。
- **決定的＆Git 親和**: 同じ入力からは常に同じ語形・同じ HTML・同じ音声を生成。辞書は 1 エントリ 1 行の JSON で差分が見やすく、PR ベースで正典化・巻き戻し（`git revert`）ができます。
- **多言語・原稿連携**: 主言語から古語・方言を派生させたり、執筆原稿（Markdown 等）内の架空語フレーズを辞書と照合して表記揺れ・未登録語を自動検出（`lint --manuscript`）できます。

---

## 動作要件とインストール

- **Python 3.10 以上**（サードパーティ依存パッケージ不要）

```bash
# GitHub から直接インストール（`dcg` コマンドが使えるようになります）
pip install "git+https://github.com/7474/dynamic-conlang-generator.git"

# ローカルに clone して編集可能インストールする場合
git clone https://github.com/7474/dynamic-conlang-generator.git
cd dynamic-conlang-generator
pip install -e .

# インストールせずに使う場合（CI や別リポジトリ連携でも利用可能）
PYTHONPATH=/path/to/dynamic-conlang-generator python -m src.autolang.cli --help
```

> 以降の手順では `dcg` コマンドで表記します。未インストールの場合は `dcg` を `python -m src.autolang.cli` に読み替えてください。

---

## 2 つの使い方（導入モデル）

| モデル | 向いているケース | 概要 |
|---|---|---|
| **A. 作品リポジトリ連携（推奨）** | 小説・ゲーム・設定資料など自分のプロジェクトに組み込む | 作品リポジトリ側に `dictionary/` と原稿・公開サイトを置き、`dcg` をツール／CI から呼ぶ |
| **B. このリポジトリをフォーク** | まず辞書単体の運用と GitHub Pages 公開だけ始めたい | フォーク直下に `dictionary/` を置き、付属の GitHub Actions と PR レビューフローをそのまま使う |

詳しい導入手順・GitHub Actions 最小例・多言語／原稿チェック／サイトカスタマイズ方法は **[実践運用ガイド (`docs/guide.md`)](docs/guide.md)** を参照してください。

---

## Quick Start（5 分で試す）

```bash
# 1. 言語を作る（サンプル設計を使う場合は --design samples/design.json を指定）
dcg create-language --id vorak --name "ヴォラク語"

# 2. 基本語彙を登録する（CSV 一括投入は `dcg --language vorak import samples/basic_terms.csv`）
dcg --language vorak register 狼 wolf --pos noun --field beast --introduced-in 第1話
dcg --language vorak register 森 forest --pos noun --field nature --introduced-in 第1話

# 3. 台詞を翻訳する（未登録語は provisional で仮登録され、翻訳履歴に残る）
dcg --language vorak translate "昨日森で狼を見た" --introduced-in 第1話 \
  --natural "昨日、森で狼を見かけた。"

# 4. 既登録語だけで決定的に訳す（LLM も自動補完も使わない）
dcg --language vorak translate "森で狼を見た" --dictionary-only --no-record

# 5. 語候補や固有名詞を試す（--register を付けたときだけ辞書へ書き込む）
dcg --language vorak propose 魔導鎧 magic armor --field war --n 3
dcg --language vorak coin-name place --origin "灰の森にある村" --parts "ash;forest"

# 6. 仮登録を確定し、不変条件を検証する（原稿チェックは --manuscript manuscripts/ を追加）
dcg --language vorak confirm --introduced-in 第1話
dcg lint --all-languages

# 7. 音声を生成し、オフライン動作する静的辞書サイトを出力する
mkdir -p _site/vorak/speech
dcg --language vorak speech "nava sylva vorak mir na" --out _site/vorak/speech/tr-000001.wav
dcg site --all-languages --out _site --audio-dir _site
```

全コマンドは JSON を 1 つ標準出力へ返します。終了コードは `0` 成功、`1` エラー（`{"error": ...}`）、`2` lint エラーです。全コマンド・引数の契約は [`specs/cli.json`](specs/cli.json) または `dcg --help` を参照してください。

---

## 主なコマンド

| 用途 | コマンド |
|---|---|
| 検証 | `lint`（`--all-languages` / `--allow-provisional` / `--manuscript` / `--base`） |
| 翻訳・音声 | `translate` / `retranslate` / `speech` |
| 語生成・派生 | `propose` / `coin-name` / `wear` / `borrow` / `map` / `preview` / `families` |
| 辞書管理 | `register` / `import` / `export` / `search` / `impact` / `gaps` / `set-gap` / `clear-gap` / `confirm` / `reject` / `revise` / `deprecate` / `lock` / `alias` |
| 設計・見直し | `design` / `apply-design` / `grammar` / `review` / `apply-review` / `propose-derivation` |
| 多言語管理 | `list-languages` / `create-language` / `derive-language` / `inherit` / `export-language` / `import-language` |
| 公開サイト | `site`（言語切替ナビ・検索・複数形式音声再生つき静的 HTML） |
| 低レベル検証 | `derive` / `translate-semantics` / `analyze` |

---

## 辞書のディレクトリ構成

```text
dictionary/<language_id>/
├── language.json             # 言語情報（名称・親言語・歴史関係・派生規則・現行設計版）
├── lexicon.json              # 辞書本体（1 エントリ 1 行 JSON）
├── roots.json                # 語根と語族メタデータ
├── designs/<version>.json    # 言語設計（全版を保持）
└── translations/<初出>.jsonl # 翻訳履歴（原文・訳文・音節・意訳・注記）
```

---

## PR ベースの運用フローと Claude Skills

1. 作業ブランチで Skills または CLI を使って翻訳・新語追加を行う（新語は `provisional`）
2. `dcg lint --all-languages --allow-provisional` を通して Pull Request を作成
3. レビュー後に `dcg confirm --introduced-in <話>`（または `--all`）で確定しマージ（`main` に `provisional` を残さない）
4. 語の改訂は `revise`（旧形は別名として保持）＋ `retranslate`、巻き戻しは `git revert`

意味場の分類・命名の由来検討・欠落概念の設計など判断を伴う作業は、同梱の Claude Code Skills（`.claude/skills/conlang-*/SKILL.md`）と組み合わせて運用できます（`conlang-design` / `conlang-import` / `conlang-translate` / `conlang-name` / `conlang-review` / `conlang-derive` / `conlang-export`）。別リポジトリでの利用方法は [`docs/guide.md`](docs/guide.md#6-claude-code-skills-を作品リポジトリで使う) を参照してください。

---

## 設定（環境変数）

| 変数 | 用途 |
|---|---|
| `DCG_ROOT` / `DCG_LANGUAGE` | `--root` / `--language` の既定値（既定: `dictionary` / `default`） |
| `DCG_REQUIRE_LANGUAGE_ID` | `1` で `default` 言語を無効化し、`--language` 指定を必須にする |
| `OPENAI_API_KEY`, `DCG_API_BASE`, `DCG_API_KEY_ENV`, `DCG_MODEL` | CLI 単体・CI で OpenAI 互換 LLM を使う場合の接続先（未設定でも動作） |
| `DCG_TTS_API_BASE`, `DCG_TTS_API_KEY_ENV`, `DCG_TTS_MODEL`, `DCG_TTS_VOICE` | 外部 TTS の接続先（未設定・失敗時はローカル合成音声へフォールバック） |
| `DCG_ALLOW_PROVISIONAL_ON_MAIN` | `1` で `main` 上の `provisional` を lint 警告に格下げする |
| `PYTHONUTF8` | Windows 環境で `1` を推奨 |

---

## フォーク運用時の GitHub Actions とブランチ保護

このリポジトリをフォークして辞書運用する（モデル B）場合、以下のワークフローが利用できます。

| ワークフロー | 契機 | 内容 |
|---|---|---|
| `.github/workflows/lint.yml` | PR、`main` への push | ユニットテストと `dcg lint` を実行し、結果を PR チェック要約に出力 |
| `.github/workflows/artifacts.yml` | `main` への push | CSV/TSV・語源・語族・欠落・全訳文の音声（キャッシュ併用で差分のみ再合成）を生成し、静的辞書サイトを GitHub Pages へ配信 |
| `.github/workflows/nightly.yml` | schedule | `dictionary/<language_id>/pending/*.txt` の未翻訳台詞を翻訳して PR を作成（既定で無効。リポジトリ変数 `DCG_NIGHTLY=1` で有効化） |

フォーク後の初期設定:
1. [`.github/CODEOWNERS`](.github/CODEOWNERS) の `@7474` をご自身のアカウント／チームへ変更する
2. GitHub Pages を使う場合は **Settings → Pages → Source** を **GitHub Actions** にする
3. **Settings → Branches / Rulesets** で `main` に PR 必須・CODEOWNERS レビュー必須・必須チェック `test-and-lint`・force push 禁止を設定する

---

## テストの実行（開発者向け）

```bash
python -m unittest discover -s tests -p 'test_*.py'
```

---

## ドキュメント一覧

### 利用者・運用者向け
- [`docs/guide.md`](docs/guide.md) — 作品リポジトリ連携・多言語運用・CI 組み込みの実践ガイド
- [`specs/cli.json`](specs/cli.json) — CLI のコマンド・引数・出力キー契約
- [`samples/README.md`](samples/README.md) — サンプル入力（設計 JSON・基本語彙 CSV・欠落定義・台詞集・命名例）
- `.claude/skills/conlang-*/SKILL.md` — Claude Code Skills 手順書

### 仕様・設計・開発記録
- [`docs/concept.md`](docs/concept.md) — コンセプトと基本方針
- [`docs/use_cases.md`](docs/use_cases.md) — 運用ユースケースと要件トレース
- [`docs/requirements.md`](docs/requirements.md) — 要求仕様
- [`docs/design.md`](docs/design.md) — 設計仕様
- [`docs/key_concerns.md`](docs/key_concerns.md) — 主要関心事
- [`docs/realization_options.md`](docs/realization_options.md) — 実現方式の比較と決定
- [`docs/implementation_readiness.md`](docs/implementation_readiness.md) — 実装フェーズと実装状況
- [`docs/spec_review.md`](docs/spec_review.md) — 仕様レビューと改訂記録
- [`docs/implementation_prompt.md`](docs/implementation_prompt.md) — 実装セッション開始用プロンプト

## License

[MIT License](LICENSE)
