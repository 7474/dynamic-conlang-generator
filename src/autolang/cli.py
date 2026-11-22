"""Deterministic CLI core (docs/design.md 1, FR-07).

Every command prints one JSON object. Exit codes: 0 success, 1 usage or data
error (``{"error": ...}``), 2 lint found errors.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

from .design import default_design, grammar_summary, normalize_design
from .dcg import WordGenerator
from .design_support import ConlangDesignSupport, apply_review, preview as preview_samples
from .etymology import WORD_KINDS, Candidate, EtymologyEngine, families_list, service_engine
from .export import export_table, gaps_list, import_entries, parse_import
from .lexicon import LexiconService
from .lint import check_manuscripts, lint_language
from .model import Entry
from .pipeline import GapForbiddenError, RuleBasedTextResolver, Translator, retranslate_records
from .site import build_site
from .speech import OpenAICompatibleTTSConfig, conlang_to_katakana, pronunciation_guide, synthesize_with_fallback, to_phonetic
from .store import DEFAULT_LANGUAGE_ID, LanguageStore, require_language_id_enabled

#: `propose --method all` が回す生成方式（docs/design.md 3.3-8）。
PROPOSE_METHODS = ("compound", "root", "stem")
#: 固有名詞の種別（docs/design.md 3.8）。
NAME_KINDS = ("place", "person", "family", "title")


class CliError(Exception):
    pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dcg", description="Dynamic Conlang Generator CLI (JSON in, JSON out)")
    parser.add_argument("--root", default=os.getenv("DCG_ROOT", "dictionary"), help="Dictionary root directory")
    parser.add_argument("--language", default=os.getenv("DCG_LANGUAGE"), help="language_id (default: 'default')")

    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list-languages", help="List languages under the root")

    p = sub.add_parser("create-language", help="Create a language directory")
    p.add_argument("--id", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--parent", default=None)
    p.add_argument("--design", default=None, help="Path to a design JSON to install as version 1")
    p.add_argument("--historical-relation", default="", choices=["", "ancestor", "descendant", "dialect"])

    p = sub.add_parser("design", help="Show the current (or given) design and grammar summary")
    p.add_argument("--version", type=int, default=None)

    p = sub.add_parser("apply-design", help="Store a design JSON as the next version")
    p.add_argument("file")

    p = sub.add_parser("lint", help="Check invariants")
    p.add_argument("--base", default=None, help="git ref to diff locked entries against")
    p.add_argument("--allow-provisional", action="store_true")
    p.add_argument("--all-languages", action="store_true")
    p.add_argument("--repo-root", default=".")
    p.add_argument("--manuscript", action="append", default=[], help="Manuscript file or directory to check conlang phrases")

    p = sub.add_parser("translate", help="Translate Japanese sentences")
    p.add_argument("sentences", nargs="*")
    p.add_argument("--file", default=None, help="File with one sentence per line")
    p.add_argument("--dictionary-only", action="store_true")
    p.add_argument("--introduced-in", default="")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-record", action="store_true")
    p.add_argument("--strict", action="store_true", help="Refuse input the seed vocabulary does not cover")
    p.add_argument("--natural", default="", help="Reader-facing natural translation to store with the record")
    p.add_argument("--context-note", default="", help="In-story or contextual note to store with the record")

    p = sub.add_parser("register", help="Register a term")
    p.add_argument("term")
    p.add_argument("gloss", nargs="*")
    p.add_argument("--conlang", default=None)
    p.add_argument("--pos", default="")
    p.add_argument("--field", default="")
    p.add_argument("--status", default="canon", choices=["canon", "provisional"])
    p.add_argument("--introduced-in", default="")
    p.add_argument("--note", default="")
    p.add_argument("--alias", action="append", default=[])
    p.add_argument("--passthrough", action="store_true")
    p.add_argument("--word-kind", default="default", choices=list(WORD_KINDS),
                   help="Wear level to apply (docs/design.md 3.3-6)")

    for name, help_text in (("confirm", "provisional -> canon"), ("reject", "delete provisional entries")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("terms", nargs="*")
        p.add_argument("--introduced-in", default=None)
        p.add_argument("--all", dest="all_entries", action="store_true", help="Apply to all provisional entries")

    p = sub.add_parser("revise", help="Replace a word form; the old form stays as an alias")
    p.add_argument("term")
    p.add_argument("new_form")

    p = sub.add_parser("deprecate", help="Stop using a word in translations")
    p.add_argument("term")

    p = sub.add_parser("lock", help="Freeze or unfreeze an entry")
    p.add_argument("term")
    p.add_argument("--unlock", action="store_true")

    p = sub.add_parser("alias", help="Add an alias headword")
    p.add_argument("term")
    p.add_argument("alias")

    p = sub.add_parser("set-gap", help="Mark a concept as absent from the language")
    p.add_argument("term")
    p.add_argument("--strategy", required=True, choices=["circumlocution", "borrow", "untranslatable", "forbid"])
    p.add_argument("--expression", default="", help="Words for circumlocution, ';' separated")
    p.add_argument("--source-language", default=None)
    p.add_argument("--note", default="")
    p.add_argument("--gloss", default="", help="';' separated")
    p.add_argument("--field", default="")
    p.add_argument("--introduced-in", default="")

    p = sub.add_parser("clear-gap", help="Remove an absent-concept entry")
    p.add_argument("term")

    p = sub.add_parser("gaps", help="List absent concepts")

    p = sub.add_parser("export", help="Export the lexicon")
    p.add_argument("--format", default="csv", choices=["csv", "tsv", "json"])
    p.add_argument("--columns", default=None, help="comma separated")
    p.add_argument("--sort", default="term", choices=["term", "conlang", "family"])
    p.add_argument("--status", default="canon", help="comma separated statuses")
    p.add_argument("--out", default=None)

    p = sub.add_parser("import", help="Bulk register from CSV/TSV/JSON")
    p.add_argument("file")
    p.add_argument("--format", default=None, choices=["csv", "tsv", "json"])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--status", default="canon", choices=["canon", "provisional"])
    p.add_argument("--word-kind", default="default", choices=list(WORD_KINDS),
                   help="Wear level to apply (docs/design.md 3.3-6)")

    p = sub.add_parser("export-language", help="Write the whole language as one JSON")
    p.add_argument("--out", default=None)

    p = sub.add_parser("import-language", help="Create a language from a bundle JSON")
    p.add_argument("file")
    p.add_argument("--as", dest="as_id", default=None)

    p = sub.add_parser("retranslate", help="Refresh stored translations whose words are all canon")
    p.add_argument("--introduced-in", default=None)
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("impact", help="Count translations that use a term")
    p.add_argument("term")

    p = sub.add_parser("derive", help="Derivational form of a base word")
    p.add_argument("base")
    p.add_argument("category", choices=["clan", "trait", "people", "child"])

    p = sub.add_parser("translate-semantics", help="Semantic slots JSON -> conlang")
    p.add_argument("semantics")

    p = sub.add_parser("analyze", help="Rule-based sentence analysis")
    p.add_argument("sentence")

    p = sub.add_parser("speech", help="Write wav audio for conlang text")
    p.add_argument("text")
    p.add_argument("--out", default="speech.wav")
    p.add_argument("--engine", default="local", choices=["local", "auto", "openai"])
    p.add_argument("--voice", default="", help="Voice name for the external TTS")
    p.add_argument("--guide", dest="guide", action="store_true", default=True,
                   help="Send the pronunciation guide to the TTS (default)")
    p.add_argument("--no-guide", dest="guide", action="store_false", help="Send the spelling as written")

    p = sub.add_parser("propose", help="Propose word candidates (writes only with --register)")
    p.add_argument("term")
    p.add_argument("gloss", nargs="*")
    p.add_argument("--field", default="")
    p.add_argument("--pos", default="")
    p.add_argument("--n", type=int, default=3)
    p.add_argument("--method", default="all", choices=["compound", "root", "stem", "all"])
    p.add_argument("--register", action="store_true", help="Register the first candidate")
    p.add_argument("--status", default="canon", choices=["canon", "provisional"])
    p.add_argument("--introduced-in", default="")
    p.add_argument("--word-kind", default="default", choices=list(WORD_KINDS),
                   help="Wear level to apply (docs/design.md 3.3-6)")

    p = sub.add_parser("coin-name", help="Coin proper-noun candidates")
    p.add_argument("kind", choices=list(NAME_KINDS))
    p.add_argument("--origin", default="", help="Free-text origin of the name")
    p.add_argument("--parts", default="", help="Components (headwords or glosses), ';' separated")
    p.add_argument("--pattern", default="")
    p.add_argument("--n", type=int, default=3)
    p.add_argument("--register", action="store_true", help="Register the first candidate")
    p.add_argument("--term", default="", help="Headword to register (defaults to the coined form)")
    p.add_argument("--introduced-in", default="")

    p = sub.add_parser("wear", help="Apply the sound-wear steps of the design")
    p.add_argument("form")
    p.add_argument("--kind", default="default", choices=["proper", "basic", "default"])
    p.add_argument("--level", type=int, default=None, help="Overrides the level of --kind")

    p = sub.add_parser("borrow", help="Adapt a foreign word to this language")
    p.add_argument("form")
    p.add_argument("--from", dest="source_language", default="", help="language_id of the source language")
    p.add_argument("--term", default="", help="Headword to register")
    p.add_argument("--register", action="store_true")
    p.add_argument("--introduced-in", default="")

    p = sub.add_parser("map", help="Map a parent form with the derivation rules")
    p.add_argument("form")

    p = sub.add_parser("preview", help="Sample words for a design without saving it")
    p.add_argument("--design", default=None, help="Path to a design JSON")
    p.add_argument("--gloss", default="", help="';' separated")
    p.add_argument("--n", type=int, default=3)

    p = sub.add_parser("families", help="List the word families of the language")
    p.add_argument("--field", default="")

    p = sub.add_parser("derive-language", help="Create a child language from a parent")
    p.add_argument("--id", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--parent", required=True)
    p.add_argument("--phonology", default="", help="Sound correspondences, 'v>w;k>g'")
    p.add_argument("--suffix", default="", help="Suffix replacements, 'in>en'")
    p.add_argument("--inherit", action="store_true", help="Take the parent's canon words right away")
    p.add_argument("--design", default=None, help="Path to a design JSON (default: the parent's design)")
    p.add_argument("--historical-relation", default="", choices=["", "ancestor", "descendant", "dialect"])

    p = sub.add_parser("inherit", help="Take the parent's new canon words into this language")
    p.add_argument("--introduced-in", default="")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("search", help="Search headwords, forms, glosses and aliases")
    p.add_argument("query")
    p.add_argument("--status", default="")
    p.add_argument("--pos", default="")
    p.add_argument("--introduced-in", default="")
    p.add_argument("--field", default="")
    # 語族の絞込。全体の `--root DIR`（辞書の置き場）と名前が同じなので dest を分ける。
    p.add_argument("--root", dest="root_filter", default="", help="Filter by word family (root form)")
    p.add_argument("--limit", type=int, default=None)

    p = sub.add_parser("propose-derivation", help="Propose derivation rules for a child language")
    p.add_argument("--parent", default="")

    p = sub.add_parser("review", help="Propose revisions for the lexicon")
    p.add_argument("--pos", default="")
    p.add_argument("--field", default="")
    p.add_argument("--status", default="")
    p.add_argument("--introduced-in", default="")
    p.add_argument("--limit", type=int, default=None)

    p = sub.add_parser("apply-review", help="Apply accepted revisions from a JSON file")
    p.add_argument("file")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("grammar", help="Grammar essentials of the current (or given) design")
    p.add_argument("--version", type=int, default=None)

    p = sub.add_parser("site", help="Build the static dictionary site")
    p.add_argument("--out", default="site")
    p.add_argument("--all-languages", action="store_true")
    p.add_argument("--audio-dir", default=None,
                   help="Directory of <translation id>.(mp3|ogg|m4a|wav) files to link from the translations page")

    return parser


def _language_id(args: argparse.Namespace) -> str:
    if args.language:
        return args.language
    if require_language_id_enabled():
        raise CliError("language_id is required (DCG_REQUIRE_LANGUAGE_ID=1); pass --language")
    return DEFAULT_LANGUAGE_ID


def _store(args: argparse.Namespace, must_exist: bool = True) -> LanguageStore:
    store = LanguageStore(Path(args.root), _language_id(args))
    if must_exist and not store.exists():
        raise CliError(f"language does not exist: {store.language_id} (root {store.root})")
    return store


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(";") if part.strip()] if value else []


def _pairs(value: str) -> list[list[str]]:
    """`v>w;k>g` 形式を `[["v", "w"], ...]` にする（docs/design.md 2.1 の `derivation`）。"""
    out: list[list[str]] = []
    for item in _split(value):
        if ">" not in item:
            raise CliError(f"expected 'old>new': {item}")
        old, new = item.split(">", 1)
        if not old.strip():
            raise CliError(f"expected 'old>new': {item}")
        out.append([old.strip(), new.strip()])
    return out


#: 音声ファイルの優先順（軽量な配信形式を先頭に、wav をフォールバックとして残す）。
AUDIO_EXTENSIONS: tuple[str, ...] = (".mp3", ".ogg", ".m4a", ".wav")


def _audio_index(
    services: list[LexiconService], audio_dir: Path | None, out_dir: Path
) -> dict[str, dict[str, list[str]]]:
    """言語ごとの `訳文 ID → 訳文ページからの相対パス一覧`（docs/design.md 3.5-5、FR-05）。

    `audio_dir` 以下（入れ子も見る）の `<訳文 ID>.(mp3|ogg|m4a|wav)` を、言語ごとに
    訳文の行へ結び付ける。複数言語が同じ訳文 ID（例 `tr-000001`）を持っていても衝突しない。
    サイトの外にあるファイルは配信されないので、出力先の下に無いディレクトリは拒否する。
    """
    if audio_dir is None:
        return {}
    audio_dir = Path(audio_dir)
    if not audio_dir.is_dir():
        raise CliError(f"audio directory does not exist: {audio_dir}")
    out_root = out_dir.resolve()
    try:
        audio_dir.resolve().relative_to(out_root)
    except ValueError as exc:
        raise CliError(f"--audio-dir must live under --out ({out_dir}) to be published") from exc

    ext_rank = {ext: idx for idx, ext in enumerate(AUDIO_EXTENSIONS)}
    found = sorted(
        (path for path in audio_dir.rglob("*") if path.is_file() and path.suffix.lower() in ext_rank),
        key=lambda p: (ext_rank[p.suffix.lower()], p.as_posix()),
    )
    out: dict[str, dict[str, list[str]]] = {}
    for service in services:
        page_dir = (out_root / service.language_id).resolve()
        known = {record.id for record in service.store.iter_translations()}
        matches = [path for path in found if path.stem in known]
        owned = [path for path in matches if service.language_id in path.resolve().relative_to(out_root).parts]
        chosen = owned or (matches if len(services) == 1 else [])
        per_lang: dict[str, list[str]] = {}
        for path in chosen:
            rel = os.path.relpath(path.resolve(), page_dir).replace(os.sep, "/")
            bucket = per_lang.setdefault(path.stem, [])
            if rel not in bucket:
                bucket.append(rel)
        if per_lang:
            out[service.language_id] = per_lang
    return out


def _part_form(
    service: LexiconService,
    engine: EtymologyEngine,
    part: str,
    *,
    register: bool = False,
    introduced_in: str = "",
) -> str:
    """命名の構成語を語形に解決する（docs/design.md 3.8-2）。

    見出し語 → グロス（既存語形）→ 3.3 の生成の順。欠落概念はエラーにして、
    迂言の語で組み立て直せるようにする。`register` のときは未登録の構成語を
    `provisional` で補完する（3.8-2「構成語が未登録なら先に補完する」）。
    """
    found = service.find(part)
    if found is not None:
        headword, entry = found
        if entry.status == "absent":
            raise CliError(f"absent concept cannot be a name part: {headword}")
        if entry.conlang:
            return entry.conlang
    if not register:
        return engine.form_for_gloss(part)
    entry = service.register(part, [part], status="provisional", introduced_in=introduced_in)
    return entry.conlang or engine.form_for_gloss(part)


def _register_candidate(
    service: LexiconService,
    term: str,
    candidate: Candidate,
    *,
    gloss: list[str],
    pos: str = "",
    origin: str = "manual",
    status: str = "canon",
    introduced_in: str = "",
    note: str = "",
) -> Entry:
    """候補を辞書へ入れる（docs/design.md 3.3-8）。語源と新語根は候補のものを残す。

    語根の書き出しは語の登録と同じ保存で行う（docs/design.md 7）。
    """
    if service.find(term) is not None:
        raise CliError(f"already registered: {term}")
    entry = service.register(term, gloss, candidate.form, pos=pos, field=candidate.field_name, origin=origin,
                             status=status, introduced_in=introduced_in, note=note or candidate.note)
    entry.etymology = candidate.etymology()
    service.add_roots(candidate.new_roots)
    service.touch()
    return entry


def _review_rows(service: LexiconService, args: argparse.Namespace) -> list[dict[str, Any]]:
    """見直しに渡すエントリ表（docs/design.md 3.4-7）。絞込は状態・品詞・意味場・導入位置。"""
    rows: list[dict[str, Any]] = []
    for term in sorted(service.entries):
        entry = service.entries[term]
        if args.status and entry.status != args.status:
            continue
        if args.pos and entry.pos != args.pos:
            continue
        if args.field and (entry.field or "") != args.field:
            continue
        if args.introduced_in and entry.introduced_in != args.introduced_in:
            continue
        rows.append({
            "term": term,
            "conlang": entry.conlang,
            "gloss": list(entry.gloss),
            "pos": entry.pos,
            "field": entry.field,
            "root": (entry.etymology or {}).get("root"),
            "status": entry.status,
            "locked": entry.locked,
        })
    if args.limit is not None:
        rows = rows[: max(0, int(args.limit))]
    return rows


def run(argv: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return 0, _dispatch(args)
    except _LintFailed as exc:
        return 2, exc.payload
    except GapForbiddenError as exc:
        return 1, {"error": str(exc), "gaps": exc.gaps}
    except (CliError, ValueError, KeyError, FileNotFoundError, json.JSONDecodeError) as exc:
        return 1, {"error": str(exc)}


def _dispatch(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.root)

    if args.command == "list-languages":
        return {"root": str(root), "languages": LanguageStore.list_languages(root)}

    if args.command == "create-language":
        design = json.loads(Path(args.design).read_text(encoding="utf-8")) if args.design else None
        store = LanguageStore.create(root, args.id, name=args.name, parent_language_id=args.parent, design=design,
                                     historical_relation=args.historical_relation)
        return {"created": store.load_language().to_dict(), "design_version": store.load_language().current_design_version}

    if args.command == "derive-language":
        # 派生言語（docs/design.md 3.7-1）。派生規則の指定が無ければ決定的な提案を使う。
        parent_store = LanguageStore(root, args.parent)
        if not parent_store.exists():
            raise CliError(f"parent language does not exist: {args.parent}")
        derivation = {"phonology_map": _pairs(args.phonology), "suffix_map": dict(_pairs(args.suffix))}
        if not derivation["phonology_map"] and not derivation["suffix_map"]:
            derivation = ConlangDesignSupport().propose_derivation(parent_store.load_design()).payload
        raw = json.loads(Path(args.design).read_text(encoding="utf-8")) if args.design else parent_store.load_design()
        store = LanguageStore.create(root, args.id, name=args.name, parent_language_id=args.parent,
                                     derivation=derivation, design=normalize_design(raw),
                                     historical_relation=args.historical_relation)
        inherited = LexiconService(store).inherit() if args.inherit else []
        return {"created": store.load_language().to_dict(), "derivation": derivation, "inherited": inherited,
                "count": len(inherited), "design_version": store.load_language().current_design_version}

    if args.command == "import-language":
        bundle = json.loads(Path(args.file).read_text(encoding="utf-8"))
        store = LanguageStore.import_bundle(root, bundle, language_id=args.as_id)
        return {"imported": store.load_language().to_dict(), "entries": len(store.load_lexicon())}

    if args.command == "lint":
        languages = LanguageStore.list_languages(root) if args.all_languages else [_language_id(args)]
        reports = [
            lint_language(LanguageStore(root, lang), base_ref=args.base, repo_root=Path(args.repo_root),
                          allow_provisional=args.allow_provisional)
            for lang in languages
        ]
        payload: dict[str, Any] = {"ok": all(r.ok for r in reports), "reports": [r.to_dict() for r in reports]}
        if args.manuscript:
            ms_report = check_manuscripts(
                root,
                [Path(p) for p in args.manuscript],
                language_id=None if args.all_languages else _language_id(args),
            )
            payload["manuscripts"] = ms_report
            if not ms_report["ok"]:
                payload["ok"] = False
        if not payload["ok"]:
            raise _LintFailed(payload)
        return payload

    if args.command in ("derive", "translate-semantics", "analyze", "speech", "wear", "preview"):
        # 辞書が無くても動く（言語があればその設計・既存語形を使う）。いずれも書き込まない。
        store = _store(args, must_exist=False)
        service = LexiconService(store, persist=False) if store.exists() else None
        generator = service.generator if service else WordGenerator()
        if args.command == "wear":
            design = service.design if service else default_design()
            engine = service_engine(service) if service else EtymologyEngine(design, {})
            levels = (design.get("wear_rules") or {}).get("levels") or {}
            level = int(args.level) if args.level is not None else int(levels.get(args.kind, 0) or 0)
            worn, steps = engine.wear(args.form, level)
            return {"form": args.form, "worn": worn, "steps": steps, "kind": args.kind, "level": level}
        if args.command == "preview":
            raw = json.loads(Path(args.design).read_text(encoding="utf-8")) if args.design else (
                service.design if service else default_design())
            design = normalize_design(raw)
            return {"design": design, "samples": preview_samples(design, _split(args.gloss), args.n)}
        if args.command == "derive":
            return {"value": generator.derive_word(args.base, args.category)}
        if args.command == "translate-semantics":
            semantics = json.loads(args.semantics)
            if not isinstance(semantics, dict):
                raise ValueError("semantics must be a JSON object")
            lookup = {}
            if service:
                lookup = {e.gloss[0]: e.conlang for e in service.entries.values() if e.gloss and e.conlang and e.status == "canon"}
            translation = generator.translate_semantics(semantics, lookup)
            return {"translation": translation, "phonetic": to_phonetic(translation)}
        if args.command == "analyze":
            return {"semantics": generator.analyze_japanese_sentence(args.sentence)}
        cfg = OpenAICompatibleTTSConfig.from_env() if args.engine != "local" else None
        # 外部 TTS へ渡すのは綴りではなく発音ガイド（docs/design.md 3.5-1、FR-05）。
        design = service.design if service else None
        guide = pronunciation_guide(args.text, design) if args.guide else ""
        wav, engine_used = synthesize_with_fallback(args.text, args.engine, cfg, voice=args.voice or None,
                                                    guide=guide or args.text)
        Path(args.out).write_bytes(wav)
        return {"out": args.out, "engine_used": engine_used, "bytes": len(wav), "phonetic": to_phonetic(args.text, design),
                "guide": guide, "reading": conlang_to_katakana(args.text, design)}

    if args.command == "site":
        languages = LanguageStore.list_languages(root) if args.all_languages else [_store(args).language_id]
        services = [LexiconService(LanguageStore(root, language), persist=False) for language in languages]
        audio = _audio_index(services, Path(args.audio_dir) if args.audio_dir else None, Path(args.out))
        files = build_site(services, Path(args.out), audio=audio)
        return {"out": args.out, "languages": [s.language_id for s in services], "files": [str(f) for f in files],
                "audio": sum(len(items) for items in audio.values())}

    store = _store(args)

    if args.command == "design":
        design = store.load_design(args.version)
        return {"language_id": store.language_id, "versions": store.design_versions(), "design": design,
                "grammar": grammar_summary(design)}

    if args.command == "apply-design":
        raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
        version = store.save_design(normalize_design(raw))
        return {"language_id": store.language_id, "design_version": version}

    if args.command == "grammar":
        design = store.load_design(args.version)
        return {"language_id": store.language_id, "design_version": int(design.get("version", 1)),
                "grammar": grammar_summary(design)}

    if args.command == "export-language":
        bundle = store.export_bundle()
        if args.out:
            Path(args.out).write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return {"out": args.out, "entries": len(bundle["lexicon"]), "translations": len(bundle["translations"])}
        return bundle

    if args.command in ("propose", "coin-name", "borrow"):
        # 候補を出すだけの呼び出しは辞書に触れない。`--register` のときだけ書く（docs/design.md 3.3-8）。
        service = LexiconService(store, persist=bool(args.register))
        engine = service_engine(service)

        if args.command == "propose":
            gloss = list(args.gloss)
            field = engine.field_for(gloss or args.term, args.field)
            methods = PROPOSE_METHODS if args.method == "all" else (args.method,)
            candidates = engine.propose(gloss, term=args.term, field=field, pos=args.pos, n=args.n,
                                        methods=methods, word_kind=args.word_kind)
            payload: dict[str, Any] = {"term": args.term, "field": field,
                                       "candidates": [c.to_dict() for c in candidates], "registered": None}
            if args.register:
                if not candidates:
                    raise CliError(f"no candidate for {args.term}")
                entry = _register_candidate(service, args.term, candidates[0], gloss=gloss, pos=args.pos,
                                            origin="gloss" if gloss else "synthetic", status=args.status,
                                            introduced_in=args.introduced_in)
                payload["registered"] = entry.to_dict()
                payload["warnings"] = list(service.last_warnings) + list(candidates[0].warnings)
            return payload

        if args.command == "coin-name":
            parts = _split(args.parts)
            if not parts:
                raise CliError("coin-name needs --parts")
            # 3.8-2: 登録するときは未登録の構成語を先に provisional で補完する。
            forms = [
                _part_form(service, engine, part, register=args.register, introduced_in=args.introduced_in)
                for part in parts
            ]
            if args.register:
                engine = service_engine(service)  # 補完した構成語も一意性の対象にする
            patterns = [str(x) for x in ((service.design.get("name_patterns") or {}).get(args.kind) or [])]
            pattern = args.pattern.strip() or (patterns[0] if patterns else "descriptive")
            candidates = []
            seen: set[str] = set()
            for index in range(max(1, int(args.n))):
                candidate = engine.coin_name(args.kind, forms, pattern=args.pattern, gloss_note=args.origin, seed=index)
                if candidate.form.lower() in seen:
                    continue
                seen.add(candidate.form.lower())
                candidates.append(candidate)
            payload = {"kind": args.kind, "pattern": pattern, "parts": forms, "gloss": parts,
                       "candidates": [c.to_dict() for c in candidates], "registered": None}
            if args.register:
                term = args.term.strip() or candidates[0].form
                entry = _register_candidate(service, term, candidates[0], gloss=parts, pos="proper", origin="gloss",
                                            introduced_in=args.introduced_in, note=args.origin)
                payload["term"] = term
                payload["registered"] = entry.to_dict()
            return payload

        source_id = args.source_language.strip()  # borrow（docs/design.md 3.9）
        source_design = None
        if source_id:
            try:  # 借用元は dcg の管理外の言語名でもよい。あればその設計を使う
                source_store = LanguageStore(root, source_id)
            except ValueError:
                source_store = None
            if source_store is not None and source_store.exists():
                source_design = source_store.load_design()
        candidate = engine.borrow(args.form, source_language=source_id, source_design=source_design)
        payload = {"source_language": source_id, "source_form": args.form, "form": candidate.form,
                   "steps": candidate.steps, "note": candidate.note, "warnings": list(candidate.warnings),
                   "registered": None}
        if args.register:
            term = args.term.strip()
            if not term:
                raise CliError("borrow --register needs --term")
            entry = _register_candidate(service, term, candidate, gloss=[], origin="loan", status="provisional",
                                        introduced_in=args.introduced_in)
            payload["term"] = term
            payload["registered"] = entry.to_dict()
        return payload

    if args.command == "apply-review":
        # `--dry-run` では 1 件も書かない（docs/design.md 3.4-7）。
        service = LexiconService(store, persist=not args.dry_run)
        raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
        suggestions = raw.get("suggestions") if isinstance(raw, dict) else raw
        if not isinstance(suggestions, list):
            raise CliError('review file must be a list or {"suggestions": [...]}')
        return apply_review(service, suggestions, dry_run=args.dry_run)

    service = LexiconService(store)

    if args.command == "translate":
        sentences = list(args.sentences)
        if args.file:
            sentences += [line.strip() for line in Path(args.file).read_text(encoding="utf-8").splitlines() if line.strip()]
        resolver = RuleBasedTextResolver(strict=args.strict, known_terms=set(service.entries) | {
            a for e in service.entries.values() for a in e.aliases})
        translator = Translator(service, resolver)
        return translator.translate(sentences, dictionary_only=args.dictionary_only, introduced_in=args.introduced_in,
                                    dry_run=args.dry_run, record=not args.no_record,
                                    natural_translation=args.natural, context_note=args.context_note)

    if args.command == "register":
        entry = service.register(args.term, args.gloss or None, args.conlang, pos=args.pos, field=args.field,
                                 status=args.status, introduced_in=args.introduced_in, note=args.note,
                                 aliases=args.alias, passthrough=args.passthrough, word_kind=args.word_kind)
        return {"term": args.term, "entry": entry.to_dict()}

    if args.command == "confirm":
        return {"confirmed": service.confirm(args.terms, introduced_in=args.introduced_in, all_entries=args.all_entries)}
    if args.command == "reject":
        return {"rejected": service.reject(args.terms, introduced_in=args.introduced_in, all_entries=args.all_entries)}
    if args.command == "revise":
        impact = sum(1 for r in store.iter_translations() if args.term in r.used_terms)
        entry = service.revise(args.term, args.new_form)
        return {"term": args.term, "entry": entry.to_dict(), "impact": impact, "same_root": service.same_root(args.term)}
    if args.command == "deprecate":
        impact = sum(1 for r in store.iter_translations() if args.term in r.used_terms)
        return {"term": args.term, "entry": service.deprecate(args.term).to_dict(), "impact": impact}
    if args.command == "lock":
        return {"term": args.term, "entry": service.lock(args.term, locked=not args.unlock).to_dict()}
    if args.command == "alias":
        return {"term": args.term, "entry": service.add_alias(args.term, args.alias).to_dict()}

    if args.command == "set-gap":
        entry = service.set_gap(args.term, args.strategy, _split(args.expression), args.source_language, args.note,
                                _split(args.gloss), args.field, args.introduced_in)
        return {"term": args.term, "entry": entry.to_dict()}
    if args.command == "clear-gap":
        service.clear_gap(args.term)
        return {"term": args.term, "cleared": True}
    if args.command == "gaps":
        return {"language_id": store.language_id, "gaps": gaps_list(service)}

    if args.command == "export":
        columns = [c.strip() for c in args.columns.split(",")] if args.columns else None
        statuses = [s.strip() for s in args.status.split(",") if s.strip()]
        text = export_table(service.entries, args.format, columns=columns, sort=args.sort, statuses=statuses)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            return {"out": args.out, "format": args.format, "rows": max(text.count("\n") - 1, 0)}
        return {"format": args.format, "content": text}

    if args.command == "import":
        path = Path(args.file)
        fmt = args.format or {".json": "json", ".tsv": "tsv"}.get(path.suffix.lower(), "csv")
        rows = parse_import(path.read_text(encoding="utf-8"), fmt)
        results = import_entries(service, rows, dry_run=args.dry_run, status=args.status,
                                 word_kind=args.word_kind)
        summary = {key: sum(1 for r in results if r["result"] == key) for key in ("registered", "skipped", "error")}
        return {"dry_run": args.dry_run, "summary": summary, "results": results}

    if args.command == "retranslate":
        return retranslate_records(service, introduced_in=args.introduced_in, dry_run=args.dry_run)

    if args.command == "impact":
        records = [r.id for r in store.iter_translations() if args.term in r.used_terms]
        return {"term": args.term, "impact": len(records), "translations": records, "same_root": service.same_root(args.term)}

    if args.command == "map":
        return {"form": args.form, "mapped": service.map_from_parent(args.form),
                "parent_language_id": service.info.parent_language_id or ""}

    if args.command == "families":
        families = families_list(service.entries, service.roots)
        if args.field:
            families = [family for family in families if (family.get("field") or "") == args.field]
        return {"language_id": service.language_id, "families": families}

    if args.command == "inherit":
        inherited = service.inherit(introduced_in=args.introduced_in, dry_run=args.dry_run)
        return {"language_id": service.language_id, "inherited": inherited, "count": len(inherited),
                "dry_run": args.dry_run}

    if args.command == "search":
        results = service.search(args.query, status=args.status or None, pos=args.pos or None,
                                 introduced_in=args.introduced_in or None, field=args.field or None,
                                 root=args.root_filter or None, limit=args.limit)
        return {"query": args.query, "count": len(results), "results": results}

    if args.command == "propose-derivation":
        parent_id = args.parent.strip() or service.info.parent_language_id or service.language_id
        parent_store = LanguageStore(root, parent_id)
        if not parent_store.exists():
            raise CliError(f"language does not exist: {parent_id}")
        result = ConlangDesignSupport().propose_derivation(parent_store.load_design())
        return {"parent_language_id": parent_id, "derivation": result.payload, "mode_used": result.mode_used}

    if args.command == "review":
        rows = _review_rows(service, args)
        result = ConlangDesignSupport().propose_review(rows, {"design": service.design})
        suggestions = result.payload.get("suggestions", [])
        return {"language_id": service.language_id, "suggestions": suggestions, "count": len(suggestions),
                "mode_used": result.mode_used}

    raise CliError(f"unknown command: {args.command}")


class _LintFailed(Exception):
    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__("lint failed")
        self.payload = payload


def main(argv: list[str] | None = None) -> int:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8")
        except Exception:
            pass
    code, payload = run(argv)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is not None:
            buffer.write(text.encode("utf-8"))
        else:
            sys.stdout.write(json.dumps(payload, ensure_ascii=True, indent=2) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
