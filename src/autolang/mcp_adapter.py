from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict

from .ai_client import OpenAICompatibleTextResolver
from .dcg import DictionaryStore, DynamicConlangGenerator
from .export import export_dictionary
from .pipeline import DcgTextPipeline, RuleBasedTextResolver
from .speech import synthesize_openai_compatible, synthesize_tone_wav, to_phonetic


class DcgMcpAdapter:
    def __init__(self, dictionary_path: Path) -> None:
        self.generator = DynamicConlangGenerator(DictionaryStore(dictionary_path))

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {"name": "dcg.register_term", "required": ["jp", "gloss"]},
            {"name": "dcg.derive_word", "required": ["base", "category"]},
            {"name": "dcg.translate_semantics", "required": ["semantics"]},
            {"name": "dcg.translate_text", "required": ["text"]},
            {"name": "dcg.synthesize_speech", "required": ["text"]},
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
            return {"value": translated, "phonetic": to_phonetic(translated)}

        if name == "dcg.translate_text":
            mode = str(arguments.get("mode", "rule"))
            resolver = RuleBasedTextResolver()
            mode_used = "rule"
            if mode in {"ai", "auto"}:
                resolver = OpenAICompatibleTextResolver()
                mode_used = "ai"
            pipeline = DcgTextPipeline(self.generator, resolver)
            try:
                result = pipeline.translate_text(arguments["text"])
            except Exception:
                pipeline = DcgTextPipeline(self.generator, RuleBasedTextResolver())
                mode_used = "rule"
                result = pipeline.translate_text(arguments["text"])
            result["phonetic"] = to_phonetic(result["translation"])
            result["mode_used"] = mode_used
            return result

        if name == "dcg.synthesize_speech":
            text = str(arguments["text"])
            engine = str(arguments.get("engine", "local"))
            if engine == "openai":
                try:
                    wav = synthesize_openai_compatible(text)
                    used = "openai"
                except Exception:
                    wav = synthesize_tone_wav(text)
                    used = "local"
            else:
                wav = synthesize_tone_wav(text)
                used = "local"
            return {
                "engine_used": used,
                "audio_base64": base64.b64encode(wav).decode("ascii"),
                "mime_type": "audio/wav",
            }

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
