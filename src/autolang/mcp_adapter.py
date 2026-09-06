from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict

from .ai_client import OpenAICompatibleTextResolver
from .design_support import ConlangDesignSupport
from .dcg import DictionaryStore, DynamicConlangGenerator
from .development_delegate import DevelopmentDelegationRequest, build_worker_delegation_packet
from .export import export_dictionary
from .pipeline import DcgTextPipeline, RuleBasedTextResolver
from .speech import synthesize_openai_compatible, synthesize_tone_wav, to_phonetic
from .worker import WorkerModelRequest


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
            {"name": "dcg.delegate_development_task", "required": ["task_title", "task_description"]},
            {"name": "dcg.design_initial_language", "required": ["settings"]},
            {"name": "dcg.revise_language_design", "required": ["current_design", "revision_request"]},
            {"name": "dcg.review_lexicon_changes", "required": ["entries", "review_request"]},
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
            worker = WorkerModelRequest.from_dict(arguments.get("worker"))
            resolver = RuleBasedTextResolver()
            mode_used = "rule"
            if mode in {"ai", "auto", "worker"} and worker.provider == "openai_compatible":
                resolver = OpenAICompatibleTextResolver(worker.as_text_config())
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
            result["worker_provider"] = worker.provider
            result["worker_model"] = worker.model if mode_used == "ai" else "rule-based-fallback"
            return result

        if name == "dcg.synthesize_speech":
            text = str(arguments["text"])
            engine = str(arguments.get("engine", "local"))
            worker = WorkerModelRequest.from_dict(arguments.get("worker"))
            if engine in {"openai", "worker"} and worker.provider == "openai_compatible":
                try:
                    wav = synthesize_openai_compatible(text, worker.as_tts_config())
                    used = "openai"
                except Exception:
                    wav = synthesize_tone_wav(text)
                    used = "local"
            else:
                wav = synthesize_tone_wav(text)
                used = "local"
            return {
                "engine_used": used,
                "worker_provider": worker.provider,
                "worker_tts_model": worker.tts_model if used == "openai" else "local-fallback",
                "audio_base64": base64.b64encode(wav).decode("ascii"),
                "mime_type": "audio/wav",
            }

        if name == "dcg.delegate_development_task":
            req = DevelopmentDelegationRequest.from_dict(arguments)
            return build_worker_delegation_packet(req)

        if name == "dcg.design_initial_language":
            worker = WorkerModelRequest.from_dict(arguments.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.propose_initial_design(arguments["settings"])
            return {
                "mode_used": result.mode_used,
                "worker_provider": worker.provider,
                "worker_model": worker.model,
                "design": result.payload,
            }

        if name == "dcg.revise_language_design":
            worker = WorkerModelRequest.from_dict(arguments.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.revise_design(arguments["current_design"], arguments["revision_request"])
            return {
                "mode_used": result.mode_used,
                "worker_provider": worker.provider,
                "worker_model": worker.model,
                "design": result.payload,
            }

        if name == "dcg.review_lexicon_changes":
            worker = WorkerModelRequest.from_dict(arguments.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.review_lexicon(arguments["entries"], arguments["review_request"])
            return {
                "mode_used": result.mode_used,
                "worker_provider": worker.provider,
                "worker_model": worker.model,
                "review": result.payload,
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
