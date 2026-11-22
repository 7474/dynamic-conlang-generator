# 実践運用ガイド（作品プロジェクトでの導入と運用）

このガイドでは、自分の作品リポジトリ（小説・ゲーム・設定資料など）へ `dynamic-conlang-generator`（`dcg`）を組み込み、多言語辞書・原稿整合チェック・音声付き静的辞書サイトを継続的に運用する実践手順をまとめます。

---

## 1. 2 つの運用モデル

### パターン A: 作品リポジトリからツールとして呼ぶ（推奨）

原稿・設定資料・公開サイトを管理する自分の作品リポジトリに `dictionary/` を置き、`dcg` はツールとしてインストールまたは隣接配置して呼び出します。

```text
my-story/
├── dictionary/               # dcg が読み書きする辞書データ
│   ├── seed_terms.csv        # 初期語彙 CSV（任意）
│   ├── vorak/                # 主言語
│   └── old_vorak/            # 派生言語（古語・方言など）
├── manuscripts/              # 小説・脚本の原稿（Markdown 等）
├── site/                     # dcg site の出力先（または独自ビルド先）
└── .github/workflows/        # lint・サイトビルド・デプロイ CI
```

**導入方法（いずれか）:**

```bash
# 方法 1: pip でインストールして `dcg` コマンドを使う（推奨）
pip install "git+https://github.com/7474/dynamic-conlang-generator.git"
dcg --help

# 方法 2: uv で都度実行する（環境を汚さない）
uvx --from "git+https://github.com/7474/dynamic-conlang-generator.git" dcg --help

# 方法 3: 隣接ディレクトリに clone してインストールなしで呼ぶ
git clone --depth 1 https://github.com/7474/dynamic-conlang-generator.git ../dynamic-conlang-generator
PYTHONPATH=../dynamic-conlang-generator python -m src.autolang.cli --help
```

> **Windows での文字化け対策**: PowerShell 等では `PYTHONUTF8=1` を設定しておくと JSON 出力やファイル読み書きの UTF-8 処理が安定します。

### パターン B: このリポジトリをフォークして使う

作品リポジトリを分けず、このリポジトリ自体をフォークして直下に `dictionary/` を置き、付属の GitHub Actions（`lint.yml` / `artifacts.yml` / `nightly.yml`）と GitHub Pages をそのまま使う方式です。

フォーク直後に必要な設定:

1. **`.github/CODEOWNERS` の書き換え**: `@7474` を自分の GitHub アカウント名（またはチーム名）に変更する
2. **GitHub Pages の有効化**: Settings → Pages → Source を **GitHub Actions** にする
3. **`main` のブランチ保護設定**: `README.md` の「フォーク運用時の GitHub Actions とブランチ保護」に従い `test-and-lint` チェックを必須にする
4. **（任意）自動翻訳バッチ `nightly.yml` を使う場合**: リポジトリ変数 `DCG_NIGHTLY=1` を設定し、未翻訳の台詞を `dictionary/<language_id>/pending/*.txt`（1 行 1 文・UTF-8）へ置く

---

## 2. 初期セットアップ（言語作成〜初期語彙・派生言語）

複数言語を扱う作品では `default` 言語を作らず、`--language` を明示する運用が安全です（環境変数 `DCG_REQUIRE_LANGUAGE_ID=1` を設定すると `--language` 省略時の誤書き込みを防止できます）。

### Step 1: 主言語を作る

`--design` を省略すると既定設計で初期化されます。独自の音韻・語順へ調整したい場合は、生成された `dictionary/vorak/designs/1.json` をコピーして編集し、`dcg apply-design` で新版として反映できます（リポジトリを clone している場合は `samples/design.json` も雛形として参照できます）。

```bash
# 主言語を作成（既定設計で版 1 を生成）
dcg --root dictionary create-language --id vorak --name "ヴォラク語"

# （任意）設計を調整して版 2 として適用する場合
# cp dictionary/vorak/designs/1.json design_v2.json  # 編集後:
# dcg --root dictionary --language vorak apply-design design_v2.json
```

### Step 2: 基本語彙を CSV から一括登録する

`term,gloss,pos,field,conlang,note` などの列で CSV を用意します（`conlang` を空にすると音韻設計と意味場に沿って自動生成されます）。

```bash
cat <<'EOF' > dictionary/seed_terms.csv
term,gloss,pos,field,conlang,note
狼,wolf,noun,beast,,森の獣
森,forest,noun,nature,,
大きい,big,adj,nature,,
水,water,noun,nature,,
見る,see,verb,,,
EOF

# まず --dry-run で衝突や解釈を確認
dcg --root dictionary --language vorak import dictionary/seed_terms.csv --dry-run

# 問題なければ確定語（canon）として投入
dcg --root dictionary --language vorak import dictionary/seed_terms.csv --status canon
```

### Step 3: 概念欠落（その言語に存在しない概念）を定義する

世界観上その民族・文化に存在しない概念は、翻訳時に誤って新語が作られないよう事前に `set-gap` で登録しておきます。迂言（`circumlocution`）の `--expression` には辞書へ登録済みの語を指定すると警告なく綺麗に収まります。

```bash
dcg --root dictionary --language vorak set-gap 海 \
  --strategy circumlocution \
  --expression "大きい;水" \
  --gloss "sea;ocean" \
  --field nature \
  --note "内陸の民であるため海を表す単独語を持たない" \
  --introduced-in 第1話
```

方針（`--strategy`）は `circumlocution`（迂言、`--expression "大きい;水"` を併用）/ `borrow`（借用、`--source-language` 併用）/ `untranslatable`（翻訳不能マーカー）/ `forbid`（使用禁止エラー）から選びます。

### Step 4: 派生言語・古語・方言を作る

親言語から音韻対応規則を与えて派生言語を作れます。古語を派生元として表現する場合は `--historical-relation ancestor`（ほかに `descendant` / `dialect`）を指定すると、辞書サイトの系譜表示が自然な向きになります。

```bash
# 音韻対応規則を適用して派生言語を作成し、親の canon 語を継承
dcg --root dictionary derive-language \
  --id old_vorak \
  --name "古ヴォラク語" \
  --parent vorak \
  --phonology "s>sh;a>aa;z>zh" \
  --historical-relation ancestor \
  --inherit

# 継承直後の語は provisional なので、確認のうえ一括確定する
dcg --root dictionary --language old_vorak confirm --all
```

---

## 3. 日常運用（台詞翻訳・原稿チェック・改訂）

### 台詞を翻訳し、意訳・演出注記つきで記録する

```bash
# まず既登録語だけで訳せるか確認（辞書には書き込まない）
dcg --root dictionary --language vorak translate "森で狼を見た" \
  --introduced-in 第1話 --dictionary-only --no-record

# 未登録語があれば意味場に沿って候補を検討・登録
dcg --root dictionary --language vorak propose 昨日 yesterday --field time --n 3
dcg --root dictionary --language vorak propose 昨日 yesterday --field time --register --status provisional --introduced-in 第1話

# 意訳・作中注記を添えて翻訳履歴へ記録
dcg --root dictionary --language vorak translate "昨日森で狼を見た" \
  --introduced-in 第1話 \
  --dictionary-only \
  --natural "昨日、森で狼を見かけた。" \
  --context-note "第1話冒頭、森の境界での会話"
```

### 執筆原稿の架空語フレーズを検証する（`lint --manuscript`）

原稿ファイル（Markdown / テキスト）内で二重山括弧 `《...》` に囲まれたラテン文字の架空語フレーズを辞書・翻訳履歴と照合し、未登録語や綴り揺れを検出できます（例: `「《nava sylva vorak mir na》」`）。

```bash
# 作業ブランチ上（仮登録語を許容して検証）
dcg --root dictionary lint --all-languages --allow-provisional --manuscript manuscripts/

# 話の確定後（仮登録を確定してから main 相当の厳格チェック）
dcg --root dictionary --language vorak confirm --introduced-in 第1話
dcg --root dictionary lint --all-languages --manuscript manuscripts/
```

終了コードは `0`（問題なし）、`1`（実行エラー）、`2`（lint エラー）です。CI でそのままマージゲートに使えます。

### 語の改訂・凍結

- **改訂**: `dcg --language vorak revise 狼 vorakh`（旧形は自動的に別名へ残り検索可能。影響する訳文は `dcg --language vorak retranslate` で再生成）
- **凍結**: 公開・印刷済みの語は `dcg --language vorak lock 狼` で変更禁止にできます（`lint --base origin/main` で凍結語の変更を自動ブロック）

### トラブルシュート（`lint` が終了コード 2 を返したとき）

| エラー種別（JSON の `check` / キー） | 原因と復旧手順 |
|---|---|
| `provisional` | 仮登録語が残っている。作業ブランチでは `--allow-provisional` を付け、マージ前に `dcg --language <id> confirm --introduced-in <話>`（または `--all`）で確定する |
| `retranslate` | `revise` で語形を変えたが翻訳履歴が古いまま。`dcg --language <id> retranslate --dry-run` で差分確認後、`retranslate` を実行して履歴を更新する |
| `manuscripts.unknown_tokens` | 原稿の `《...》` 内に辞書未登録の語形がある。綴りミスなら原稿を修正、語形改訂後なら新語形へ更新、新語なら辞書へ登録して `lint` を再実行する |
| `locked` | 凍結済みの語が変更されている。意図しない変更なら元へ戻し、やむを得ない場合のみ `dcg --language <id> lock <term> --unlock` を明示実行する |

---

## 4. 音声生成と静的辞書サイトの公開

### 訳文音声の生成とサイトビルド

`dcg site --audio-dir` は `--out` 配下にある `<訳文ID>.(mp3|ogg|m4a|wav)` を言語ごとに自動探索し、複数形式があれば軽量形式（`.mp3` 等）を先頭に `<source>` で並べます。複数言語が同じ `tr-000001` を持っていても衝突しません。

```bash
# 例: 訳文ごとの音声を <out>/<language_id>/speech/<record_id>.wav へ出力
mkdir -p _site/vorak/speech
dcg --root dictionary --language vorak speech "nava sylva vorak mir na" \
  --out _site/vorak/speech/tr-000001.wav

# 外部 TTS を使う場合（OPENAI_API_KEY 等を設定し --engine auto）
# 未設定・障害時は決定的なローカル 16kHz 合成音声へ自動フォールバックします

# 全言語の静的サイトを生成（言語切替ナビ・検索・音声プレイヤー付き）
dcg --root dictionary site --all-languages --out _site --audio-dir _site
```

生成される静的サイトは外部 CSS/JS/CDN を一切読み込まず、オフラインでも動作します。

### 作品サイトへの組み込み・厳格 CSP 運用時の注意

生成 HTML を自前の作品ポータルへ統合し、厳格な Content-Security-Policy（`script-src 'self'` 等）や独自 JS プレイヤーを併用する場合は、ビルド後処理で以下のインライン要素を差し替えます。

- `index.html`（辞書検索）: `<script type="application/json" id="lexicon-data">` 直後のインライン `<script>` を外部スクリプトへ差し替え
- `translations.html`（訳文音声）: `<div class="audio-tools" ...>...</div>` と `<script data-dcg-audio>...</script>` を除去し、外部プレイヤーへ差し替え

---

## 5. GitHub Actions（作品リポジトリ向け最小例）

パターン A（作品リポジトリ）で PR 検証と静的サイトビルドを自動化する最小ワークフロー例です。

```yaml
name: Conlang Lint & Site Build

on:
  pull_request:
  push:
    branches: [main]

jobs:
  verify:
    runs-on: ubuntu-latest
    env:
      PYTHONUTF8: "1"
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install dynamic-conlang-generator
        run: pip install "git+https://github.com/7474/dynamic-conlang-generator.git"

      - name: Lint dictionaries and manuscripts
        run: |
          if [ "${{ github.event_name }}" = "pull_request" ]; then
            dcg --root dictionary lint --all-languages --allow-provisional \
              --base "origin/${{ github.base_ref }}" --manuscript manuscripts/
          else
            dcg --root dictionary lint --all-languages --manuscript manuscripts/
          fi

      - name: Build static dictionary site
        run: dcg --root dictionary site --all-languages --out _site
```

ここから先は GitHub Pages（`actions/deploy-pages`）や Cloudflare Pages（`wrangler pages deploy _site`）など好みのホスティングへそのまま配信できます。

---

## 6. Claude Code Skills を作品リポジトリで使う

本リポジトリには 7 つの運用スキル（`.claude/skills/conlang-*/SKILL.md`）が同梱されています。

| スキル | 用途 |
|---|---|
| `conlang-design` | 作品設定から言語設計 JSON を起案・プレビュー・適用 |
| `conlang-import` | 初期用語集（CSV/JSON）の整理と一括登録 |
| `conlang-translate` | 話単位の台詞翻訳・新語仮登録・欠落概念登録・PR 作成 |
| `conlang-name` | 由来説明からの固有名詞（地名・人名・称号等）命名 |
| `conlang-review` | 類似語・発音しにくい語の検出と安全な改訂 |
| `conlang-derive` | 古語・方言・隣国語の系統的派生と借用語対応 |
| `conlang-export` | 設定資料・読者向け辞書データの整形と出力 |

**作品リポジトリ（パターン A）で使う場合:**

1. 本リポジトリの `.claude/skills/conlang-*` を作品リポジトリの `.claude/skills/` へコピー（またはサブモジュール参照）する
2. 作品リポジトリ側で `dcg` をインストールするか、隣接パス（`PYTHONPATH=../dynamic-conlang-generator`）を案内する
3. Claude Code 上で「第 1 話の台詞を `vorak` で翻訳して」「`old_vorak` を古語として派生させて」のように依頼する（Claude 自身が意味場分類や命名の判断を担うため、外部 LLM の API キーは不要です）
