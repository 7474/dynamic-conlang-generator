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

from .design import grammar_summary, normalize_design
from .dcg import WordGenerator
from .export import export_table, gaps_list, import_entries, parse_import
from .lexicon import LexiconService
from .lint import lint_language
from .pipeline import GapForbiddenError, RuleBasedTextResolver, Translator, retranslate_records
from .speech import OpenAICompatibleTTSConfig, synthesize_with_fallback, to_phonetic
from .store import DEFAULT_LANGUAGE_ID, LanguageStore, require_language_id_enabled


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

    p = sub.add_parser("design", help="Show the current (or given) design and grammar summary")
    p.add_argument("--version", type=int, default=None)

    p = sub.add_parser("apply-design", help="Store a design JSON as the next version")
    p.add_argument("file")

    p = sub.add_parser("lint", help="Check invariants")
    p.add_argument("--base", default=None, help="git ref to diff locked entries against")
    p.add_argument("--allow-provisional", action="store_true")
    p.add_argument("--all-languages", action="store_true")
    p.add_argument("--repo-root", default=".")

    p = sub.add_parser("translate", help="Translate Japanese sentences")
    p.add_argument("sentences", nargs="*")
    p.add_argument("--file", default=None, help="File with one sentence per line")
    p.add_argument("--dictionary-only", action="store_true")
    p.add_argument("--introduced-in", default="")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-record", action="store_true")
    p.add_argument("--strict", action="store_true", help="Refuse input the seed vocabulary does not cover")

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

    for name, help_text in (("confirm", "provisional -> canon"), ("reject", "delete provisional entries")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("terms", nargs="*")
        p.add_argument("--introduced-in", default=None)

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
        store = LanguageStore.create(root, args.id, name=args.name, parent_language_id=args.parent, design=design)
        return {"created": store.load_language().to_dict(), "design_version": store.load_language().current_design_version}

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
        payload = {"ok": all(r.ok for r in reports), "reports": [r.to_dict() for r in reports]}
        if not payload["ok"]:
            raise _LintFailed(payload)
        return payload

    if args.command in ("derive", "translate-semantics", "analyze", "speech"):
        store = _store(args, must_exist=False)
        service = LexiconService(store, persist=False) if store.exists() else None
        generator = service.generator if service else WordGenerator()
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
        wav, engine_used = synthesize_with_fallback(args.text, args.engine, cfg)
        Path(args.out).write_bytes(wav)
        return {"out": args.out, "engine_used": engine_used, "bytes": len(wav), "phonetic": to_phonetic(args.text)}

    store = _store(args)

    if args.command == "design":
        design = store.load_design(args.version)
        return {"language_id": store.language_id, "versions": store.design_versions(), "design": design,
                "grammar": grammar_summary(design)}

    if args.command == "apply-design":
        raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
        version = store.save_design(normalize_design(raw))
        return {"language_id": store.language_id, "design_version": version}

    if args.command == "export-language":
        bundle = store.export_bundle()
        if args.out:
            Path(args.out).write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return {"out": args.out, "entries": len(bundle["lexicon"]), "translations": len(bundle["translations"])}
        return bundle

    service = LexiconService(store)

    if args.command == "translate":
        sentences = list(args.sentences)
        if args.file:
            sentences += [line.strip() for line in Path(args.file).read_text(encoding="utf-8").splitlines() if line.strip()]
        resolver = RuleBasedTextResolver(strict=args.strict, known_terms=set(service.entries) | {
            a for e in service.entries.values() for a in e.aliases})
        translator = Translator(service, resolver)
        return translator.translate(sentences, dictionary_only=args.dictionary_only, introduced_in=args.introduced_in,
                                    dry_run=args.dry_run, record=not args.no_record)

    if args.command == "register":
        entry = service.register(args.term, args.gloss or None, args.conlang, pos=args.pos, field=args.field,
                                 status=args.status, introduced_in=args.introduced_in, note=args.note,
                                 aliases=args.alias, passthrough=args.passthrough)
        return {"term": args.term, "entry": entry.to_dict()}

    if args.command == "confirm":
        return {"confirmed": service.confirm(args.terms, introduced_in=args.introduced_in)}
    if args.command == "reject":
        return {"rejected": service.reject(args.terms, introduced_in=args.introduced_in)}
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
        results = import_entries(service, rows, dry_run=args.dry_run, status=args.status)
        summary = {key: sum(1 for r in results if r["result"] == key) for key in ("registered", "skipped", "error")}
        return {"dry_run": args.dry_run, "summary": summary, "results": results}

    if args.command == "retranslate":
        return retranslate_records(service, introduced_in=args.introduced_in, dry_run=args.dry_run)

    if args.command == "impact":
        records = [r.id for r in store.iter_translations() if args.term in r.used_terms]
        return {"term": args.term, "impact": len(records), "translations": records, "same_root": service.same_root(args.term)}

    raise CliError(f"unknown command: {args.command}")


class _LintFailed(Exception):
    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__("lint failed")
        self.payload = payload


def main(argv: list[str] | None = None) -> int:
    code, payload = run(argv)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
