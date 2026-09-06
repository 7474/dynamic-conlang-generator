# 実現方式の検討

`docs/requirements.md` と `docs/use_cases.md` が定める運用を、どの構成で実現するかを比較する。
要件は方式に依存しない目標として据え置き、本書は方式ごとの実現性・運用性・構築コストを扱う。

## 1. 論点

現行の設計（`docs/design.md`）は、翻訳・辞書・設計支援・履歴・認可・ログを備えた決定的なコアシステム（Web API / MCP / UI）を前提にしている。Phase 5〜10 の実装量は大きく、運用開始までの構築コストが高い。

一方、運用の主体が作者と少数の編集者で、操作の多くが「判断」（語の採否、設計の好み、演出）であるなら、判断は LLM と人に任せ、決定的である必要がある部分だけを小さなツールに切り出し、永続化・レビュー・CI を GitHub に載せる構成で同じユースケースを満たせる可能性がある。

## 2. 前提の見直し: 何が決定的でなければならないか

要件の「決定性」を分解すると、必要なのは次の3つで、語生成のアルゴリズム全体ではない。

| 必要な決定性 | 理由 | 実現手段 |
|---|---|---|
| 一度採用した語が変わらない | 語彙固定（方針1） | 辞書をコミットすること自体で担保される。生成過程が決定的である必要はない |
| 既登録語だけの文の再翻訳が一致する | NFR-02、UC-03 の2周目 | 辞書照合と語順並べは純関数。小さなツールで済む |
| 不変条件が破られない | 一意性、凍結、欠落の非補完、状態遷移 | 検証器（lint）。生成側ではなく検証側に決定性を置く |

つまり「候補を誰が作るか」は自由度が高い。LLM が語族・音象徴・摩耗の規則を読んで候補を作り、検証器が規則違反を弾き、人が採用し、コミットで固定する、という分担が成立する。候補列そのものの再現性（UC-04 受け入れ確認）は、この構成では「同一条件で同じ候補が出る」から「採用した語が検証を通り固定される」に弱める必要がある。

## 3. 方式の候補

### 方式A: 決定的コアシステム（現行設計）
Web API / MCP サーバ / UI / 辞書・履歴・翻訳履歴ストア / 認可 / レート制御 / 構造化ログを自前で持つ。

### 方式B: リポジトリ＋Skills＋最小ツール＋GitHub
- 永続化: リポジトリ内の JSON（現行の `dictionary/` 配置をそのまま使う）
- 判断と組み立て: Claude の Skills（設計・翻訳・命名・見直し・派生・出力の手順書）
- 決定的処理: 既存の `src/autolang` を核にした CLI（照合翻訳、候補生成、摩耗、借用適応、検証、出力、音声）
- レビューと正典化: Pull Request。仮登録＝PR、確定＝マージ、却下＝クローズ、履歴＝git log、取り消し＝revert
- CI: GitHub Actions で検証器を回し、エクスポートと音声を成果物として生成、辞書サイトを Pages に配信
- 認可・監査: GitHub のリポジトリ権限、CODEOWNERS、PR 履歴

```mermaid
flowchart LR
  subgraph author["作者 / 編集"]
    CC["Claude Code + Skills"]
  end
  subgraph repo["GitHub リポジトリ"]
    D["dictionary/&lt;lang&gt;/*.json<br/>translations/*.jsonl<br/>designs/*.json"]
    PR["Pull Request<br/>= 仮登録"]
    M["main<br/>= 正典"]
  end
  subgraph ci["GitHub Actions"]
    L["dcg lint<br/>一意性・凍結・欠落・スキーマ・再翻訳一致"]
    X["export<br/>CSV/TSV・語源ノート・wav"]
    P["Pages<br/>辞書サイト"]
  end
  CC -- "dcg translate / propose / wear / borrow" --> CLI["CLI 核<br/>src/autolang"]
  CLI --> D
  CC -- "ブランチに書いて PR" --> PR
  PR --> L
  L -- "green + レビュー" --> M
  M --> X --> P
```

### 方式C: B から始めて必要時に A へ
B を採り、JSON スキーマと CLI の入出力を A の契約（`docs/design.md` 2章）と同じにしておく。編集者が増える、Claude Code を使わない利用者が出る、外部システム連携が要る、のいずれかが起きた時点で CLI を MCP サーバ／Web API で包む。

## 4. ユースケースごとの実現方法（方式B）

| UC | 方式Bでの実現 | 決定的ツール | Skill | GitHub | 実現性 |
|---|---|---|---|---|---|
| 01 起案 | Skill が設定を聞き取り `design.json` 案を作る。CLI でプレビュー生成。PR で採用 | `dcg preview` | design | PR | 高 |
| 02 一括登録 | Skill が CSV を読み、語族規則に沿って候補を作り、CLI で検証して JSON に書く | `dcg import --dry-run`, `dcg lint` | import | PR | 高 |
| 03 台詞翻訳 | Skill が設計と辞書を読み、既登録語は CLI で照合翻訳、未登録語は候補を作って `provisional` で追加、翻訳履歴を追記、PR | `dcg translate --dictionary-only`, `dcg propose`, `dcg lint` | translate | PR＝仮登録、マージ＝確定 | 高 |
| 04 造語 | Skill が複合・語根派生・新語幹の候補を提示。採用語を CLI で検証 | `dcg propose`, `dcg lint` | coin | PR | 高（候補列の再現性は弱める） |
| 05 見直し | Skill が提案し、採用分を改訂。影響件数は翻訳履歴ファイルを grep | `dcg impact` | review | PR、CODEOWNERS で凍結語を保護 | 高 |
| 06 設計改訂 | 新版を `designs/N.json` に追加。既存語は触らない | `dcg preview`, `dcg lint` | design | PR | 高 |
| 07 派生言語 | ディレクトリを追加し `language.json` に親と派生規則。写像は CLI | `dcg derive-language`, `dcg map` | derive | PR | 高 |
| 08 固有名詞・透過 | エントリ属性。lint が透過語の非補完を検証 | `dcg lint` | translate | — | 高 |
| 09 出力 | CI がマージごとに CSV/TSV・語源ノート・欠落一覧を生成し Pages に配信 | `dcg export`, `dcg families`, `dcg gaps` | export | Actions, Pages | 高 |
| 10 複数作品 | リポジトリまたはディレクトリを分ける | — | — | リポジトリ権限 | 高 |
| 11 運用AIの自動翻訳 | Skill を Claude Code で実行、または Actions から Claude API で夜間実行。結果は PR | 同 03 | translate | PR、確定は人 | 中（無人実行は API キーと Actions 分の追加） |
| 12 巻き戻し | `git revert`、PR クローズ、ブランチ削除 | — | — | git | 高 |
| 13 バックアップ・移行 | git そのもの。DB 化するなら JSON を読み込む | `dcg export-language` | — | git | 高 |
| 14 音声 | CLI が wav を生成。CI で変更された訳文の wav を成果物に。再生は手元 | `dcg speech` | — | Actions artifact | 中（ブラウザ再生は Pages に wav を置く） |
| 15 検索 | Pages の辞書サイトに検索。作業中は Claude Code の grep | `dcg export --json` | — | Pages | 中 |
| 16 命名 | Skill が由来を構成語に分解し、CLI がパターン適用と摩耗を行う | `dcg coin-name`, `dcg wear` | name | PR | 高 |
| 17 類義語 | Skill が意味場を判定し、`dcg propose --field` で語根派生 | `dcg propose` | translate | PR | 高 |
| 18 借用 | CLI が音韻適応 | `dcg borrow` | borrow | PR | 高 |
| 19 存在しない概念 | エントリ `status=absent`。Skill が方針どおりに組み立て、lint が補完されていないことを検証 | `dcg lint`, `dcg translate` | translate | PR | 高 |

## 5. 要件への影響（方式Bを採る場合の読み替え）

| 要件 | 方式Aでの実現 | 方式Bでの読み替え |
|---|---|---|
| FR-07 MCP | MCP サーバが全ツールを公開 | Skills と CLI が同じ操作を提供。他エージェント連携が要る時点で CLI を MCP で包む（方式C） |
| FR-08 Web API/UI | 自前 UI | 閲覧・検索は Pages の静的サイト、確定・却下は PR、翻訳入力は Claude Code。自前 UI は持たない |
| FR-01 変更操作・履歴・取り消し | ストアと履歴ログ | git のコミット・revert・blame。`history.jsonl` は不要 |
| FR-04 仮登録→確定 | `status` の遷移 | PR＝仮登録、マージ＝確定。`status` は残し、lint が「main に `provisional` を入れない」または「入れてよい」を運用設定で選ぶ |
| FR-10 翻訳履歴 | ストア | `translations/<episode>.jsonl` をコミット。影響件数は CLI が走査 |
| NFR-02 再現性 | 全生成が決定的 | 照合翻訳・摩耗・借用適応・写像・検証は決定的。候補生成は決定的経路（CLI）と LLM 経路の両方を許し、採用語はコミットで固定 |
| NFR-03 コスト | FaaS 常駐 | サーバ無し。Claude の利用料と Actions の実行時間のみ |
| NFR-04 認可・レート制御 | トークン・上限 | GitHub の権限とブランチ保護。レート制御は不要（人がマージする） |
| NFR-04 API キー | 環境変数 | LLM は Claude 自身が担うため OpenAI 互換キーは不要。TTS キーだけ Actions secrets |
| NFR-06 可観測性 | 構造化ログ | PR・コミット履歴・Actions ログ。fallback 率の集計は不要になる |
| 受け入れ基準 | サンプルセリフ集のテスト | 同じ。CI で `dcg lint` と再翻訳一致を回す |

要件の目標（何ができるか）は変わらない。変わるのは FR-07/FR-08 の「提供形態」と NFR-02 の「決定性の置き場所」。

## 6. 比較

| 観点 | 方式A | 方式B | 方式C |
|---|---|---|---|
| 構築コスト | 大。Phase 5〜10 の全実装 | 小。CLI 核は既存コードの延長、Skills は手順書、Actions は2〜3本 | Bと同じ。後で包む分は契約が同じなら小 |
| 運用コスト | サーバ・鍵・監視 | ゼロ運用。Claude 利用料のみ | Bと同じ |
| 語彙固定・正典性 | ストアの状態遷移 | git とレビューで自然に担保。監査性は A より高い | 同 |
| 再現性 | 高 | 照合・検証・摩耗・借用は高。候補生成は採用語の固定で代替 | 同 |
| 非エンジニアの操作 | UI で完結 | Claude Code か Claude アプリ＋GitHub 連携が要る。閲覧は Pages で可 | 必要になった時点で UI を足す |
| 同時編集 | ストアのロック | PR の競合解決。少人数なら問題にならない | 同 |
| 外部連携 | MCP / API | Skills 内に閉じる | MCP で包んで開く |
| 無人実行 | サーバが常時受ける | Actions から Claude API を呼ぶ構成が別途要る | 同 |
| 音声再生 | UI で再生 | 手元 CLI か Pages 上の wav | 同 |
| 撤退・移行 | ストアから出力 | git がそのまま資産 | 同 |

## 7. 方式Bの構成要素

### 7.1 CLI 核（決定的・既存コードの延長）
`src/autolang` を核にし、次のサブコマンドを揃える。すべて JSON を読み書きし、標準出力は JSON。

| コマンド | 役割 | 対応要件 |
|---|---|---|
| `lint` | スキーマ、一意性、凍結語の不変、欠落の非補完、透過語、状態遷移、翻訳履歴の再翻訳一致 | FR-01, FR-04, FR-12, NFR-02 |
| `translate --dictionary-only` | 既登録語と欠落だけで訳文と phonetic を作る。未解決語は列挙して終了 | FR-04, FR-03, FR-05, FR-12 |
| `propose --gloss --field --n` | 複合・語根派生・新語幹の候補を語源付きで出す | FR-02, FR-11 |
| `coin-name --kind --parts` | 命名パターン適用と摩耗 | FR-11 |
| `wear` / `borrow` / `map` | 摩耗、借用適応、親語写像 | FR-11, FR-09 |
| `import --dry-run` | 一括登録の検証と適用 | FR-01 |
| `export` / `families` / `gaps` | CSV/TSV、語源ノート、語族一覧、欠落一覧 | FR-01, FR-11, FR-12 |
| `impact --term` | 翻訳履歴の走査 | FR-10 |
| `speech` | wav 生成（外部TTS→ローカル） | FR-05 |
| `preview --design` | 設計案でのサンプル生成 | FR-06 |

### 7.2 Skills（判断と手順）
`.claude/skills/` に置く。各 Skill は `docs/design.md` の該当節と現行の `design.json` を読んでから動き、書き込みは必ず CLI の `lint` を通してブランチにコミットし、PR を開く。

| Skill | 手順の骨子 | UC |
|---|---|---|
| `conlang-design` | 設定の聞き取り → 設計案 → `preview` → 採否 → `designs/N.json` → PR | 01, 06 |
| `conlang-translate` | 台詞を受ける → `translate --dictionary-only` → 未解決語の意味場判定と欠落確認 → `propose` から採用 → `provisional` で追記 → 翻訳履歴追記 → `lint` → PR | 03, 11, 17, 19 |
| `conlang-import` | CSV を読む → 語族規則に沿って `propose` → `import` → PR | 02 |
| `conlang-name` | 由来を構成語に分解 → `coin-name` → 採否 → PR | 16 |
| `conlang-review` | 絞込 → 提案 → `impact` → 採用分を改訂（旧形は別名）→ PR | 05 |
| `conlang-derive` | 親と派生規則 → `derive-language` → PR | 07, 18 |
| `conlang-export` | `export` / `families` / `gaps` を整えて設定資料にまとめる | 09 |

### 7.3 GitHub Actions
| ワークフロー | 契機 | 内容 |
|---|---|---|
| `lint` | PR | `dcg lint` と `python -m unittest`。凍結語の差分があれば失敗 |
| `artifacts` | main へのマージ | `export`・`families`・`gaps`・変更訳文の `speech` を成果物に。Pages 用の静的サイトを生成して配信 |
| `nightly`（任意） | schedule | Claude API で未翻訳の台詞ファイルを翻訳し PR を開く。無人運用が要るときだけ |

### 7.4 ガバナンスの対応

| 要件の概念 | GitHub での対応 |
|---|---|
| 仮登録 | PR（ブランチ上の `provisional` エントリ） |
| 確定 | マージ。マージ時に Actions が `provisional` → `canon` を書き換えるか、`provisional` のまま main に入れて後から一括確定するかは運用設定 |
| 却下 | PR クローズ |
| 一括確定・却下 | 話単位の PR |
| 改訂・廃止・凍結 | 通常のコミット。凍結語は CODEOWNERS と lint で保護 |
| 履歴・取り消し | git log / revert |
| 認可 | リポジトリ権限、ブランチ保護、必須レビュー |
| 監査 | PR とコミットのメタデータ |

## 8. 方式Bのリスクと手当

| リスク | 手当 |
|---|---|
| LLM の判断がセッション間でぶれる | Skills が必ず設計と語族規則を読み、`lint` を通す。ぶれてよい部分（候補）と、ぶれてはいけない部分（照合・検証）を分ける |
| 候補列の再現性が無い | UC-04 の受け入れ確認を「採用語が検証を通り固定される」に弱める。決定的経路として `propose` は残す |
| 非エンジニアが Claude Code を使えない | 閲覧は Pages、確定は PR の Web UI。翻訳の実行は Claude アプリの GitHub 連携でも可能。それでも足りなければ方式C |
| 音声の即時再生 | Pages に wav を置く。手元では `dcg speech` |
| 同時編集の競合 | 話単位で PR を分ける運用。JSON は1行1エントリの形式にして差分を小さくする |
| 無人運用 | 当面は人が Claude Code で回す。夜間バッチが要るなら `nightly` を足す |
| 辞書が数千語になったときの JSON | 1言語1ファイルで問題ない規模。超えたら意味場ごとに分割 |

## 9. 推奨と決定

方式C（B から始める）を推奨し、作者の判断で採用が決まった。理由は次の3点。

1. 要件の目標は変えずに、実装量を Phase 5〜10 の全実装から「CLI の数コマンド＋Skills の手順書＋Actions 2本」に落とせる。CLI 核は既存の `src/autolang` の延長で、辞書 JSON の配置と形式も現行のまま使える
2. 正典管理（方針6）と語彙固定（方針1）は、自前のストアより git と PR のほうが自然に、かつ監査性高く担保できる
3. JSON スキーマと CLI 入出力を `docs/design.md` 2章の契約に合わせておけば、後で MCP や Web API で包む道が閉じない

採用に伴い反映した内容:
- `docs/requirements.md`: FR-01 履歴を git に、FR-04 仮登録を PR に、FR-07 を CLI / Skills / 包装に、FR-08 を辞書サイト・PR・Skills に、FR-10 を翻訳履歴ファイルに、NFR-01〜06 を 5 章の読み替えで書き直した
- `docs/design.md`: 1 章に全体像・Skills・Actions・環境変数、2.4 を git 履歴規約、3.11 に `lint`、4〜6 章を認可・可観測性・包装契約に書き直した
- `docs/implementation_readiness.md`: Phase 5〜10 を データ形式と CLI 核 → 語生成ツール → Skills → GitHub → 品質 → 包装（必要時）に組み替えた
- `specs/openapi.yaml` / `specs/mcp_tools.json` は包装契約として残す。契約テストは Phase 5 で CLI の JSON 入出力に対して回すよう移す
