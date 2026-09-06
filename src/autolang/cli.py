from __future__ import annotations

import argparse
import json
from pathlib import Path

from .dcg import DictionaryStore, DynamicConlangGenerator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Dynamic Conlang Generator CLI")
    parser.add_argument(
        "--dictionary",
        default="dictionary/lexicon.json",
        help="Path to dictionary JSON file",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    register = sub.add_parser("register", help="Register a new Japanese term")
    register.add_argument("jp", help="Japanese term")
    register.add_argument("gloss", nargs="+", help="Gloss parts in English")

    derive = sub.add_parser("derive", help="Generate a derivational form")
    derive.add_argument("base", help="Base conlang word")
    derive.add_argument("category", choices=["clan", "trait", "people", "child"])

    translate = sub.add_parser("translate", help="Translate semantics JSON")
    translate.add_argument("semantics", help="JSON object string")

    analyze = sub.add_parser("analyze", help="Analyze a Japanese sentence")
    analyze.add_argument("sentence", help="Japanese sentence")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    store = DictionaryStore(Path(args.dictionary))
    dcg = DynamicConlangGenerator(store)

    if args.command == "register":
        result = dcg.register_term(args.jp, args.gloss)
        print(result)
        return 0

    if args.command == "derive":
        print(dcg.derive_word(args.base, args.category))
        return 0

    if args.command == "translate":
        semantics = json.loads(args.semantics)
        print(dcg.translate_semantics(semantics))
        return 0

    if args.command == "analyze":
        print(json.dumps(dcg.analyze_japanese_sentence(args.sentence), ensure_ascii=False))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
