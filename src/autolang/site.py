"""静的な辞書サイトの生成（FR-08、UC-09 / UC-15、docs/design.md 1.6 の `artifacts.yml`）。

`main` へのマージ後に CI が呼び、辞書・語源・語族・欠落一覧・文法要点・訳文と音声を
1 つのディレクトリに書き出す。標準ライブラリのみで完結し、外部の CSS/JS/CDN を一切
読み込まない（CSS も JS も HTML に直書きする）。検索と絞込は埋め込みの素の JavaScript
で行い、JavaScript を切っていても一覧は読める。

可変テキストは全て `html.escape` を通す（見出し語・注記・訳文は作者の入力）。
出力は決定的で、並び順は固定、生成時刻・ホスト名・絶対パスは埋め込まない（NFR-02）。
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

from .design import grammar_summary
from .etymology import families_list
from .export import etymology_note, gaps_list, structure_note
from .speech import conlang_to_katakana

if TYPE_CHECKING:  # 循環 import を避ける
    from .lexicon import LexiconService

# 言語ごとのページ（ファイル名, 見出し）。並びはナビゲーションの並びでもある。
PAGES: tuple[tuple[str, str], ...] = (
    ("index.html", "辞書"),
    ("etymology.html", "語源"),
    ("families.html", "語族"),
    ("gaps.html", "欠落"),
    ("grammar.html", "文法"),
    ("translations.html", "訳文"),
)

# 辞書ページに載せる状態（`absent` は欠落ページが持つ）。既定の表示は `canon`（UC-09）。
LISTED_STATUSES = ("canon", "provisional", "deprecated")

STATUS_LABELS = {
    "canon": "確定",
    "provisional": "仮登録",
    "deprecated": "廃止",
    "absent": "欠落",
}

STRATEGY_LABELS = {
    "circumlocution": "迂言",
    "borrow": "借用",
    "untranslatable": "翻訳不能",
    "forbid": "禁止",
}

POS_LABELS = {
    "noun": "名詞",
    "verb": "動詞",
    "adj": "形容詞",
    "adv": "副詞",
    "pron": "代名詞",
    "proper": "固有名詞",
    "num": "数詞",
}

FIELD_LABELS = {
    "sacred": "神聖・共鳴",
    "nature": "自然・風土",
    "emotion": "感情・心",
    "person": "人・関係",
    "war": "武具・闘争",
    "speech": "言葉・音",
    "bureaucracy": "管理・統制",
    "beast": "鳥獣・生き物",
    "magic": "魔術・神秘",
}

MARKER_LABELS = {
    "past": "過去",
    "negation": "否定",
    "question": "疑問",
    "plural": "複数",
}

SUFFIX_LABELS = {
    "clan": "氏族・集団",
    "trait": "性質・特徴",
    "people": "民・人々",
    "child": "子・派生",
}

RELATION_LABELS = {
    "ancestor": "派生元の現代語",
    "descendant": "古語・祖語",
    "dialect": "近縁語・方言",
}

CSS = """
:root {
  color-scheme: light dark;
  --bg: #fbfaf7; --fg: #1d1c1a; --muted: #5f5c56; --line: #ddd8cd;
  --accent: #7a4a24; --card: #ffffff; --mark: #f0e6d2;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #16181b; --fg: #e9e6e0; --muted: #a5a099; --line: #333840;
    --accent: #d8a86b; --card: #1d2025; --mark: #3a3323;
  }
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--fg);
  font-family: system-ui, -apple-system, "Segoe UI", "Hiragino Kaku Gothic ProN",
    "Hiragino Sans", "Noto Sans JP", "Yu Gothic", Meiryo, sans-serif;
  line-height: 1.7;
}
.wrap { max-width: 60rem; margin: 0 auto; padding: 1.5rem 1rem 4rem; }
h1 { font-size: 1.5rem; margin: 0 0 .25rem; }
h2 { font-size: 1.15rem; margin: 2rem 0 .5rem; border-bottom: 1px solid var(--line); padding-bottom: .25rem; }
h3 { font-size: 1rem; margin: 1.25rem 0 .25rem; }
a { color: var(--accent); }
p.lead { color: var(--muted); margin: .25rem 0 1rem; }
nav.lang-switcher { display: flex; flex-wrap: wrap; gap: .35rem; margin: .75rem 0 .25rem; }
nav.lang-switcher a {
  padding: .25rem .7rem; border: 1px solid var(--line); border-radius: .4rem;
  text-decoration: none; background: var(--card); font-weight: 600; font-size: .9rem;
}
nav.lang-switcher a[aria-current="page"] { background: var(--accent); color: var(--bg); border-color: var(--accent); }
nav.tabs { display: flex; flex-wrap: wrap; gap: .5rem; margin: .75rem 0 1.5rem; }
nav.tabs a {
  padding: .25rem .75rem; border: 1px solid var(--line); border-radius: 999px;
  text-decoration: none; background: var(--card);
}
nav.tabs a.current, nav.tabs a[aria-current="page"] { background: var(--accent); color: var(--bg); border-color: var(--accent); }
form.filters { display: flex; flex-wrap: wrap; gap: .5rem; margin-bottom: 1rem; }
form.filters input, form.filters select, form.filters button {
  font: inherit; padding: .35rem .5rem; border: 1px solid var(--line);
  border-radius: .35rem; background: var(--card); color: var(--fg);
}
form.filters button { cursor: pointer; }
form.filters input[type="search"] { flex: 1 1 14rem; min-width: 10rem; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: .95rem; }
th, td { border-bottom: 1px solid var(--line); padding: .4rem .6rem; text-align: left; vertical-align: top; }
th { color: var(--muted); font-weight: 600; white-space: nowrap; }
td.conlang { font-weight: 600; }
.count { color: var(--muted); font-size: .9rem; margin: 0 0 .5rem; }
.empty { color: var(--muted); padding: 1rem 0; }
ul.plain { list-style: none; padding: 0; margin: 0; }
ul.plain > li { border-bottom: 1px solid var(--line); padding: .6rem 0; }
.langs { display: grid; gap: .75rem; grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr)); }
.langs a {
  display: block; padding: .9rem 1rem; border: 1px solid var(--line);
  border-radius: .5rem; background: var(--card); text-decoration: none;
}
.langs strong { display: block; font-size: 1.05rem; }
.langs span { display: block; color: var(--muted); font-size: .9rem; }
.tag {
  display: inline-block; background: var(--mark); border-radius: .3rem;
  padding: 0 .4rem; font-size: .85rem; color: var(--fg);
}
.note { color: var(--muted); font-size: .9rem; }
.steps { color: var(--muted); font-size: .9rem; word-break: break-all; }
.audio-tools { display: flex; align-items: center; gap: .5rem; margin: .5rem 0 1rem; font-size: .9rem; color: var(--muted); }
.audio-tools button {
  font: inherit; padding: .2rem .65rem; border: 1px solid var(--line); border-radius: .35rem;
  background: var(--card); color: var(--fg); cursor: pointer;
}
.audio-tools button[aria-pressed="true"] { border-color: var(--accent); background: var(--mark); color: var(--accent); font-weight: 600; }
audio { width: 100%; max-width: 24rem; margin-top: .4rem; }
footer { color: var(--muted); font-size: .85rem; border-top: 1px solid var(--line); margin-top: 3rem; padding-top: .75rem; }
"""

AUDIO_MIME_TYPES: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
}

# 検索・絞込（UC-15）＋URL クエリ初期適用・リセットボタン対応（Issue #13）。
SEARCH_JS = """
(function () {
  var node = document.getElementById("lexicon-data");
  var table = document.getElementById("lexicon");
  var counter = document.getElementById("count");
  var empty = document.getElementById("no-hit");
  var resetBtn = document.querySelector("[data-filter-reset]");
  if (!node || !table) { return; }
  var records = [];
  try { records = (JSON.parse(node.textContent) || {}).entries || []; } catch (err) { records = []; }
  var index = {};
  for (var i = 0; i < records.length; i++) {
    var rec = records[i];
    var hay = [rec.term, rec.conlang, rec.reading || "", (rec.gloss || []).join(" "),
               (rec.aliases || []).join(" "), rec.note || "", rec.etymology || "", rec.structure || ""].join(" ");
    index[rec.term] = {
      hay: hay.toLowerCase(),
      status: rec.status || "", pos: rec.pos || "", field: rec.field || "",
      root: rec.root || "", introduced_in: rec.introduced_in || ""
    };
  }
  var rows = table.tBodies.length ? table.tBodies[0].rows : [];
  var query = document.getElementById("q");
  var facets = ["status", "pos", "field", "root", "introduced_in"];
  var controls = [];
  for (var f = 0; f < facets.length; f++) {
    var control = document.getElementById("f-" + facets[f]);
    if (control) { controls.push([facets[f], control]); }
  }
  try {
    var params = new URLSearchParams(window.location.search || "");
    if (query && params.get("q")) { query.value = params.get("q"); }
    for (var p = 0; p < controls.length; p++) {
      var val = params.get(controls[p][0]);
      if (val) { controls[p][1].value = val; }
    }
  } catch (e) {}
  function apply() {
    var text = query ? query.value.trim().toLowerCase() : "";
    var shown = 0;
    for (var r = 0; r < rows.length; r++) {
      var row = rows[r];
      var rec = index[row.getAttribute("data-term")] || {};
      var ok = !text || (rec.hay || "").indexOf(text) >= 0;
      for (var c = 0; ok && c < controls.length; c++) {
        var want = controls[c][1].value;
        if (want && (rec[controls[c][0]] || "") !== want) { ok = false; }
      }
      row.hidden = !ok;
      if (ok) { shown++; }
    }
    if (counter) { counter.textContent = shown + " / " + rows.length + " 語"; }
    if (empty) { empty.hidden = shown !== 0 || rows.length === 0; }
  }
  if (query) {
    query.addEventListener("input", apply);
    query.form.addEventListener("submit", function (event) { event.preventDefault(); apply(); });
  }
  for (var c2 = 0; c2 < controls.length; c2++) { controls[c2][1].addEventListener("change", apply); }
  if (resetBtn) {
    resetBtn.addEventListener("click", function () {
      if (query) { query.value = ""; }
      for (var c3 = 0; c3 < controls.length; c3++) { controls[c3][1].value = ""; }
      apply();
    });
  }
  apply();
})();
"""

# 訳文ページ用の軽量音声制御（排他再生・0.75x ゆっくり再生。音声があるページのみ出力）。
AUDIO_JS = """
(function () {
  var players = Array.prototype.slice.call(document.querySelectorAll("audio"));
  if (!players.length) { return; }
  var storage = null;
  try { storage = window.localStorage; } catch (e) { storage = null; }
  var rate = 1;
  if (storage && Number(storage.getItem("dcg-audio-rate")) === 0.75) { rate = 0.75; }
  var toggle = document.getElementById("audio-rate-toggle");
  function applyRate(next) {
    rate = next;
    for (var i = 0; i < players.length; i++) {
      players[i].playbackRate = rate;
      if ("preservesPitch" in players[i]) { players[i].preservesPitch = true; }
      if ("mozPreservesPitch" in players[i]) { players[i].mozPreservesPitch = true; }
      if ("webkitPreservesPitch" in players[i]) { players[i].webkitPreservesPitch = true; }
    }
    if (toggle) {
      toggle.setAttribute("aria-pressed", String(rate < 1));
      toggle.textContent = rate < 1 ? "0.75x（ゆっくり）" : "1.0x（標準）";
    }
    if (storage) { try { storage.setItem("dcg-audio-rate", String(rate)); } catch (e) {} }
  }
  for (var j = 0; j < players.length; j++) {
    players[j].addEventListener("play", function (event) {
      for (var k = 0; k < players.length; k++) {
        if (players[k] !== event.target && !players[k].paused) { players[k].pause(); }
      }
    });
  }
  if (toggle) {
    var bar = toggle.parentNode;
    if (bar) { bar.hidden = false; }
    toggle.addEventListener("click", function () { applyRate(rate < 1 ? 1 : 0.75); });
  }
  applyRate(rate);
})();
"""


# --- 小さなヘルパ -----------------------------------------------------------


def _esc(value: Any) -> str:
    """全ての可変テキストはここを通す（属性値でも使えるよう quote=True）。"""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _join(values: Iterable[Any], separator: str = "; ") -> str:
    return _esc(separator.join(str(v) for v in values if str(v).strip()))


def _inline_json(text: str) -> str:
    """`<script type="application/json">` に安全に埋める（タグを閉じさせない）。"""
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def _root_of(entry: Any) -> str:
    return str((entry.etymology or {}).get("root") or "")


def _roots(service: "LexiconService") -> dict[str, Any]:
    """語根表。サービスが写しを持つならそれを、無ければ保存済みの roots.json を使う。"""
    held = getattr(service, "roots", None)
    if isinstance(held, dict):
        return held
    return service.store.load_roots()


def _pos_label(pos: str) -> str:
    return POS_LABELS.get(pos, pos)


def _field_label(field: str) -> str:
    return FIELD_LABELS.get(field, field)


def _steps_text(etymology: dict[str, Any] | None, *, historical_relation: str = "") -> str:
    """語源 steps を読者向けの日本語成立過程に整形する（Issue #7 / #10 / #12）。"""
    if not etymology:
        return ""
    parts = []
    for step in etymology.get("steps") or []:
        if not isinstance(step, dict):
            continue
        op = str(step.get("op", ""))
        form = str(step.get("form", ""))
        detail = str(step.get("detail", ""))
        if op == "root":
            label = f"語根 {form}" if form else "語根"
        elif op == "compound":
            label = f"複合 {form}" if form else "複合"
        elif op == "affix":
            affix = detail.split(":", 1)[-1] if ":" in detail else detail
            label = f"接辞 -{affix} → {form}" if affix and form else (f"派生 {form}" if form else "接辞派生")
        elif op == "ablaut":
            change = detail.split(":", 1)[-1].replace(">", " → ") if ":" in detail else detail
            label = f"母音交替（{change}）→ {form}" if change and form else f"母音交替 {form}"
        elif op == "wear":
            wear_labels = {
                "drop_unstressed_vowel": "無強勢母音の脱落",
                "assimilate_cluster": "子音群の同化",
                "drop_final_coda": "語末子音の脱落",
                "soften_intervocalic": "母音間子音の軟化",
                "trim_final_liquid": "語末流音の摩耗",
            }
            w_desc = wear_labels.get(detail, detail)
            label = f"音変化（{w_desc}）→ {form}" if w_desc else f"音変化 → {form}"
        elif op == "loan":
            label = f"借用（{detail}）→ {form}" if detail else f"借用 → {form}"
        elif op == "map":
            src = detail.split(":", 1)[-1] if ":" in detail else detail
            if historical_relation == "ancestor" and src and form:
                label = f"古形 *{form} → 後代形 {src}"
            elif src and form:
                label = f"{src} → {form}"
            else:
                label = f"音韻対応 {form}"
        else:
            label = f"{op}:{form}" if form else op
        parts.append(label)
    return " → ".join(parts)


def _document(title: str, body: str, *, extra_head: str = "") -> str:
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        f"<style>{CSS}</style>\n"
        f"{extra_head}"
        "</head>\n"
        "<body>\n"
        '<div class="wrap">\n'
        f"{body}\n"
        "<footer>架空言語辞書サイト（オフライン閲覧対応）</footer>\n"
        "</div>\n"
        "</body>\n"
        "</html>\n"
    )


def _lang_switcher(service: "LexiconService", current: str, languages: list["LexiconService"]) -> str:
    if len(languages) <= 1:
        return ""
    links = []
    for lang in languages:
        label = lang.info.name or lang.language_id
        attr = ' aria-current="page"' if lang.language_id == service.language_id else ""
        links.append(f'<a href="../{_esc(lang.language_id)}/{current}"{attr}>{_esc(label)}</a>')
    return '<nav class="lang-switcher" aria-label="言語切替">' + "".join(links) + "</nav>"


def _tabs(current: str) -> str:
    links = ['<a href="../index.html">言語一覧</a>']
    for filename, label in PAGES:
        attr = ' class="current" aria-current="page"' if filename == current else ""
        links.append(f'<a href="{filename}"{attr}>{_esc(label)}</a>')
    return '<nav class="tabs" aria-label="辞典内移動">' + "".join(links) + "</nav>"


def _relation_subtitle(service: "LexiconService") -> str:
    info = service.info
    parent = service.parent()
    parent_name = (parent.info.name or parent.language_id) if parent is not None else (info.parent_language_id or "")
    if not parent_name:
        return "基本言語・語彙と文法の記録"
    rel = info.historical_relation
    if rel == "ancestor":
        return f"系譜：{info.name or service.language_id}（古語・祖語） → {parent_name}"
    if rel == "dialect":
        return f"近縁語・方言：{parent_name}"
    return f"系譜：{parent_name} → {info.name or service.language_id}"


def _header(service: "LexiconService", current: str, languages: list["LexiconService"] | None = None) -> str:
    info = service.info
    name = info.name or service.language_id
    subtitle = _relation_subtitle(service)
    switcher = _lang_switcher(service, current, languages or [])
    parts = [
        f"<h1>{_esc(name)}</h1>",
        f'<p class="lead">{_esc(subtitle)}</p>',
    ]
    if switcher:
        parts.append(switcher)
    parts.append(_tabs(current))
    return "\n".join(parts)


def _table(headers: list[str], rows: list[list[str]], empty_text: str) -> str:
    """行の各セルは escape 済みの HTML 断片。"""
    if not rows:
        return f'<p class="empty">{_esc(empty_text)}</p>'
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _status_label(status: str) -> str:
    return f"{STATUS_LABELS.get(status, status)}"


# --- 各ページ ---------------------------------------------------------------


def _listed_entries(service: "LexiconService") -> list[tuple[str, Any]]:
    """辞書ページに載せる語。見出し語の辞書順で固定する。"""
    return [
        (term, service.entries[term])
        for term in sorted(service.entries)
        if service.entries[term].status in LISTED_STATUSES
    ]


def lexicon_data(service: "LexiconService") -> dict[str, Any]:
    """辞書ページの検索用データ（`<language_id>/lexicon.json` の中身）。"""
    entries = []
    for term, entry in _listed_entries(service):
        form = entry.conlang or ""
        reading = conlang_to_katakana(form, service.design) if form else ""
        entries.append({
            "term": term,
            "conlang": form,
            "reading": reading,
            "gloss": list(entry.gloss),
            "aliases": list(entry.aliases),
            "pos": entry.pos,
            "field": entry.field,
            "root": _root_of(entry),
            "status": entry.status,
            "introduced_in": entry.introduced_in,
            "origin": entry.origin,
            "passthrough": entry.passthrough,
            "note": entry.note,
            "structure": structure_note(entry),
            "etymology": etymology_note(entry),
        })
    return {"language_id": service.language_id, "entries": entries}


def _facet(name: str, label: str, values: list[str], labels: dict[str, str] | None = None) -> str:
    if not values:
        return ""
    options = [f'<option value="">{_esc(label)}（すべて）</option>']
    for value in values:
        text = (labels or {}).get(value, value)
        options.append(f'<option value="{_esc(value)}">{_esc(text)}</option>')
    return f'<select id="f-{_esc(name)}" aria-label="{_esc(label)}">' + "".join(options) + "</select>"


def _dictionary_page(
    service: "LexiconService", data_json: str, languages: list["LexiconService"] | None = None
) -> str:
    items = _listed_entries(service)
    rows: list[list[str]] = []
    for term, entry in items:
        form = entry.conlang or ""
        reading = conlang_to_katakana(form, service.design) if form else ""
        reading_html = f'<div class="note">読み: {_esc(reading)}</div>' if reading else ""
        aliases = f'<div class="note">別名: {_join(entry.aliases)}</div>' if entry.aliases else ""
        note = f'<div class="note">{_esc(entry.note)}</div>' if entry.note else ""
        rows.append([
            f'<strong>{_esc(term)}</strong>{aliases}',
            f'<span class="conlang">{_esc(form)}</span>{reading_html}{note}',
            _join(entry.gloss, ", "),
            _esc(_pos_label(entry.pos)),
            _esc(_field_label(entry.field)),
            _esc(_root_of(entry)),
            f'<span class="tag">{_esc(_status_label(entry.status))}</span>',
            _esc(entry.introduced_in),
        ])
    headers = ["見出し語", "語形・読み", "意味・グロス", "品詞", "分野", "語根", "状態", "初出"]
    if rows:
        head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
        body = "".join(
            f'<tr data-term="{_esc(term)}">' + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
            for (term, _entry), row in zip(items, rows)
        )
        table = (
            '<div class="scroll"><table id="lexicon">'
            f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
        )
    else:
        table = '<p class="empty">まだ語がない。</p><table id="lexicon" hidden><tbody></tbody></table>'

    def distinct(key) -> list[str]:
        return sorted({value for value in (key(entry) for _t, entry in items) if value})

    facets = "".join([
        '<input type="search" id="q" placeholder="見出し語・語形・読み・意味・別名で検索" aria-label="検索">',
        _facet("status", "状態", [s for s in LISTED_STATUSES if any(e.status == s for _t, e in items)], STATUS_LABELS),
        _facet("pos", "品詞", distinct(lambda e: e.pos), POS_LABELS),
        _facet("field", "分野", distinct(lambda e: e.field), FIELD_LABELS),
        _facet("root", "語根", distinct(_root_of)),
        _facet("introduced_in", "初出", distinct(lambda e: e.introduced_in)),
        '<button type="button" data-filter-reset>リセット</button>',
    ])
    body = (
        f"{_header(service, 'index.html', languages)}\n"
        f'<form class="filters" role="search">{facets}</form>\n'
        f'<p class="count" id="count">{len(items)} 語</p>\n'
        f"{table}\n"
        '<p class="empty" id="no-hit" hidden>条件に合う語がない。</p>\n'
        f'<script type="application/json" id="lexicon-data">{_inline_json(data_json)}</script>\n'
        f"<script>{SEARCH_JS}</script>"
    )
    return _document(f"{service.info.name or service.language_id} 辞書", body)


def _etymology_page(service: "LexiconService", languages: list["LexiconService"] | None = None) -> str:
    rows = []
    rel = service.info.historical_relation
    for term, entry in _listed_entries(service):
        if not entry.etymology:
            continue
        loan = (entry.etymology or {}).get("loan_from") or ""
        struct = structure_note(entry) or etymology_note(entry)
        lore = entry.note or ""
        rows.append([
            _esc(term),
            _esc(entry.conlang or ""),
            _esc(struct),
            f'<span class="steps">{_esc(_steps_text(entry.etymology, historical_relation=rel))}</span>',
            _esc(lore),
            _esc(loan),
        ])
    body = (
        f"{_header(service, 'etymology.html', languages)}\n"
        "<h2>語源と語構成</h2>\n"
        '<p class="lead">各語の語構成（語根・複合・接辞・音変化）と、作品世界での背景・由来を示す。</p>\n'
        + _table(["見出し語", "語形", "語構成", "音韻・成立過程", "背景・由来", "借用元"], rows, "語源の記録がある語はまだない。")
    )
    return _document(f"{service.info.name or service.language_id} 語源", body)


def _families_page(service: "LexiconService", languages: list["LexiconService"] | None = None) -> str:
    # absent（概念欠落）語は欠落ページが持つため、語族ページの「語根なし」に混入させない（Issue #7）。
    visible_entries = {
        term: entry
        for term, entry in service.entries.items()
        if entry.status in LISTED_STATUSES and not entry.passthrough
    }
    families = families_list(visible_entries, _roots(service))
    blocks = []
    for family in families:
        root = family.get("root")
        members = family.get("members") or []
        if not root and not members:
            continue
        title = f"語根 〈{_esc(root)}〉" if root else "独立語・固有名詞"
        meta = []
        if family.get("field"):
            meta.append(f'分野: {_esc(_field_label(str(family["field"])))}')
        if family.get("meaning"):
            meta.append(f'核義: {_esc(family["meaning"])}')
        root_note = family.get("note") or ""
        rows = [
            [
                _esc(member.get("term")),
                _esc(member.get("conlang") or ""),
                _join(member.get("gloss") or [], ", "),
                f'<span class="tag">{_esc(_status_label(str(member.get("status", ""))))}</span>',
            ]
            for member in members
        ]
        blocks.append(
            f"<h3>{title}</h3>\n"
            + (f'<p class="note">{"／".join(meta)}</p>\n' if meta else "")
            + (f'<p class="note">{_esc(root_note)}</p>\n' if root_note else "")
            + _table(["見出し語", "語形", "意味・グロス", "状態"], rows, "この語根の派生語はまだない。")
        )
    body = (
        f"{_header(service, 'families.html', languages)}\n"
        "<h2>語族</h2>\n"
        '<p class="lead">語根とその派生語の一覧。同じ分野の語は共通の語根から枝分かれする。</p>\n'
        + ("\n".join(blocks) if blocks else '<p class="empty">語族はまだない。</p>')
    )
    return _document(f"{service.info.name or service.language_id} 語族", body)


def _gaps_page(service: "LexiconService", languages: list["LexiconService"] | None = None) -> str:
    rows = []
    for gap in gaps_list(service):
        scope = "分野全体" if gap.get("scope") == "field" else "個別概念"
        strategy = str(gap.get("strategy") or "")
        field_val = str(gap.get("field") or "")
        rows.append([
            _esc(gap.get("term") or f'（{_field_label(field_val) or "未分類"} の全体）'),
            _join(gap.get("gloss") or [], ", "),
            _esc(_field_label(field_val)),
            _esc(scope),
            f'<span class="tag">{_esc(STRATEGY_LABELS.get(strategy, strategy))}</span>',
            _join(gap.get("expression") or [], "＋"),
            _esc(gap.get("source_language") or ""),
            _esc(gap.get("note") or ""),
            _esc(gap.get("introduced_in") or ""),
        ])
    body = (
        f"{_header(service, 'gaps.html', languages)}\n"
        "<h2>存在しない概念</h2>\n"
        '<p class="lead">この言語の文化・世界観において存在しない概念と、その言い換えや扱いを示す。</p>\n'
        + _table(
            ["概念", "意味", "分野", "範囲", "表現方針", "迂言表現", "借用元", "文化的背景", "初出"],
            rows,
            "欠落として設定された概念はまだない。",
        )
    )
    return _document(f"{service.info.name or service.language_id} 欠落一覧", body)


def _humanize_sentence_frame(frame: str) -> str:
    slot_labels = {
        "time": "時",
        "location": "場所",
        "subject": "主語",
        "object": "目的語",
        "verb": "動詞",
    }
    tokens = [slot_labels.get(tok, tok) for tok in str(frame or "").split() if tok]
    return " ― ".join(tokens) if tokens else str(frame or "")


def _grammar_page(service: "LexiconService", languages: list["LexiconService"] | None = None) -> str:
    grammar = grammar_summary(service.design)
    raw_frame = str(grammar.get("sentence_frame", ""))
    rows = [
        [_esc("基本語順"), _esc(grammar.get("word_order", ""))],
        [_esc("文の構成順"), _esc(_humanize_sentence_frame(raw_frame))],
        [_esc("複合語の区切り"), _esc(grammar.get("compound_separator", ""))],
        [_esc("空白・欠落記号"), _esc(grammar.get("gap_marker", ""))],
    ]
    marker_rows = [
        [_esc(MARKER_LABELS.get(key, key)), _esc(value)]
        for key, value in sorted((grammar.get("markers") or {}).items())
    ]
    suffix_rows = [
        [_esc(SUFFIX_LABELS.get(key, key)), _esc(value)]
        for key, value in sorted((grammar.get("derivational_suffixes") or {}).items())
    ]
    syllable = service.design.get("syllable") or {}
    phon_rows = [
        [_esc("頭子音"), _join(syllable.get("onsets") or [], " ")],
        [_esc("母音"), _join(syllable.get("nuclei") or [], " ")],
        [_esc("末子音"), _join(syllable.get("codas") or [], " ")],
    ]
    body = (
        f"{_header(service, 'grammar.html', languages)}\n"
        "<h2>文法の要点</h2>\n"
        + _table(["項目", "内容"], rows, "文法の要点がない。")
        + "\n<h2>文法マーカー</h2>\n"
        + _table(["文法機能", "語形"], marker_rows, "マーカーの指定はない。")
        + "\n<h2>派生接辞</h2>\n"
        + _table(["意味区分", "接辞"], suffix_rows, "派生接辞の指定はない。")
        + "\n<h2>音節構造</h2>\n"
        + _table(["位置", "音素"], phon_rows, "音節構造の指定はない。")
    )
    return _document(f"{service.info.name or service.language_id} 文法", body)


def _audio_element(sources: str | Iterable[str]) -> str:
    """単一パスまたは複数形式（例: mp3 + wav）の `<audio>` 要素を返す。"""
    if isinstance(sources, str):
        items = [sources] if sources.strip() else []
    else:
        items = [str(item) for item in sources if str(item).strip()]
    if not items:
        return ""
    if len(items) == 1:
        return f'<audio controls preload="metadata" src="{_esc(items[0])}"></audio>'
    tags = []
    for src in items:
        suffix = Path(src).suffix.lower()
        mime = AUDIO_MIME_TYPES.get(suffix)
        type_attr = f' type="{_esc(mime)}"' if mime else ""
        tags.append(f'<source src="{_esc(src)}"{type_attr}>')
    return '<audio controls preload="metadata">' + "".join(tags) + "</audio>"


def _language_audio(audio: dict[str, Any], language_id: str) -> dict[str, str | list[str]]:
    """`audio` が言語別ネスト辞書か、従来の平坦な `record_id -> path` かを吸収する。"""
    if not audio:
        return {}
    if any(isinstance(value, dict) for value in audio.values()):
        scoped = audio.get(language_id)
        return dict(scoped) if isinstance(scoped, dict) else {}
    return dict(audio)


def _translations_page(
    service: "LexiconService",
    audio: dict[str, str | list[str]],
    languages: list["LexiconService"] | None = None,
) -> str:
    records = sorted(
        service.store.iter_translations(),
        key=lambda record: (record.introduced_in, record.id, record.source_text),
    )
    items = []
    has_audio = False
    for record in records:
        gaps = "／".join(
            f'{gap.get("term", "")}: {STRATEGY_LABELS.get(str(gap.get("strategy", "")), gap.get("strategy", ""))}'
            for gap in record.gaps
            if isinstance(gap, dict)
        )
        reading = conlang_to_katakana(record.translation, service.design) if record.translation else ""
        parts = [
            f'<div class="note">{_esc(record.introduced_in or "記録")}</div>',
            f"<div><strong>{_esc(record.translation)}</strong></div>",
        ]
        if reading:
            parts.append(f'<div class="note">読み: {_esc(reading)}</div>')
        if record.phonetic:
            parts.append(f'<div class="note">音節: {_esc(record.phonetic)}</div>')
        if getattr(record, "natural_translation", ""):
            parts.append(f"<div>意訳: {_esc(record.natural_translation)}</div>")
        parts.append(f"<div>逐語: {_esc(record.source_text)}</div>")
        if getattr(record, "context_note", ""):
            parts.append(f'<div class="note">{_esc(record.context_note)}</div>')
        if gaps:
            parts.append(f'<div class="note">概念欠落: {_esc(gaps)}</div>')
        if record.used_terms:
            parts.append(f'<div class="note">構成語: {_join(record.used_terms, "、")}</div>')
        source = audio.get(record.id)
        if source:
            audio_tag = _audio_element(source)
            if audio_tag:
                has_audio = True
                parts.append(audio_tag)
        items.append(f'<li id="{_esc(record.id)}">' + "".join(parts) + "</li>")
    listing = (
        '<ul class="plain">' + "".join(items) + "</ul>"
        if items
        else '<p class="empty">訳文はまだない。</p>'
    )
    audio_tools = (
        '<div class="audio-tools" hidden><span>再生速度:</span>'
        '<button type="button" id="audio-rate-toggle" aria-pressed="false">1.0x（標準）</button></div>\n'
        if has_audio
        else ""
    )
    audio_script = f"\n<script data-dcg-audio>{AUDIO_JS}</script>" if has_audio else ""
    body = (
        f"{_header(service, 'translations.html', languages)}\n"
        "<h2>訳文と発音</h2>\n"
        '<p class="lead">作中で使われた文・語句と発音の一覧。</p>\n'
        f"{audio_tools}"
        f"{listing}"
        f"{audio_script}"
    )
    return _document(f"{service.info.name or service.language_id} 訳文", body)


def _index_page(services: list["LexiconService"]) -> str:
    cards = []
    for service in services:
        info = service.info
        counts = sum(1 for entry in service.entries.values() if entry.status == "canon")
        tr_count = sum(1 for _ in service.store.iter_translations())
        meta = f"収録語数: {counts} 語" + (f"／訳文 {tr_count} 件" if tr_count else "")
        rel_text = _relation_subtitle(service)
        cards.append(
            f'<a href="{_esc(service.language_id)}/index.html">'
            f"<strong>{_esc(info.name or service.language_id)}</strong>"
            f"<span>{_esc(meta)}</span>"
            f"<span>{_esc(rel_text)}</span></a>"
        )
    listing = '<div class="langs">' + "".join(cards) + "</div>" if cards else '<p class="empty">言語がまだない。</p>'
    body = (
        "<h1>辞書サイト</h1>\n"
        '<p class="lead">各言語の語彙・語源・語族・存在しない概念・文法・訳文の記録。</p>\n'
        + listing
    )
    return _document("辞書サイト", body)


# --- 生成 -------------------------------------------------------------------


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def build_site(services: list["LexiconService"], out_dir: Path, *,
               audio: dict[str, Any] | None = None) -> list[Path]:
    """静的な辞書サイトを `out_dir` に書き、生成したファイルを並び順を固定して返す。

    `services` は言語ごとの `LexiconService`、`audio` は 訳文 ID → 音声ファイルの
    相対パス（または言語 ID → 訳文 ID → 相対パス一覧）。
    辞書が空でも語根が無くても翻訳履歴が無くても例外は投げない。
    """
    out_dir = Path(out_dir)
    audio = dict(audio or {})
    ordered = sorted(services, key=lambda service: service.language_id)
    written: list[Path] = [_write(out_dir / "index.html", _index_page(ordered))]
    for service in ordered:
        base = out_dir / service.language_id
        data_json = json.dumps(lexicon_data(service), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        scoped_audio = _language_audio(audio, service.language_id)
        written.append(_write(base / "lexicon.json", data_json))
        written.append(_write(base / "index.html", _dictionary_page(service, data_json, ordered)))
        written.append(_write(base / "etymology.html", _etymology_page(service, ordered)))
        written.append(_write(base / "families.html", _families_page(service, ordered)))
        written.append(_write(base / "gaps.html", _gaps_page(service, ordered)))
        written.append(_write(base / "grammar.html", _grammar_page(service, ordered)))
        written.append(_write(base / "translations.html", _translations_page(service, scoped_audio, ordered)))
    return written
