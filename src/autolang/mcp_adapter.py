from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from .dcg import DictionaryStore, DynamicConlangGenerator
from .export import export_dictionary


class DcgMcpAdapter:
    def __init__(self, dictionary_path: Path) -> None:
        self.generator = DynamicConlangGenerator(DictionaryStore(dictionary_path))

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {"name": "dcg.register_term", "required": ["jp", "gloss"]},
            {"name": "dcg.derive_word", "required": ["base", "category"]},
            {"name": "dcg.translate_semantics", "required": ["semantics"]},
            {"name": "dcg.list_dictionary", "required": []},
            {"name": "dcg.export_dictionary", "required": ["format"]},
        ]

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name == "dcg.register_term":
            value = self.generator.register_term(arguments["jp"], arguments["gloss"])
            return {"term": arguments["jp"], "value": value}

        if name == "dcg.derive_word":
            value = self.generator.derive_word(arguments["base"], arguments["category"])
            return {"value": value}

        if name == "dcg.translate_semantics":
            translated = self.generator.translate_semantics(arguments["semantics"])
            return {"value": translated}

        if name == "dcg.list_dictionary":
            entries = [
                {"term": term, "conlang": conlang}
                for term, conlang in sorted(self.generator.dictionary.items())
            ]
            return {"entries": entries}

        if name == "dcg.export_dictionary":
            content = export_dictionary(self.generator.dictionary, arguments["format"])
            return {"format": arguments["format"], "content": content}

        raise ValueError(f"Unsupported tool: {name}")
