from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import sys
from typing import IO
from typing import Any, Dict

from .ai_client import OpenAICompatibleTextResolver
from .design_support import ConlangDesignSupport
from .dcg import DictionaryStore, DynamicConlangGenerator
from .export import export_dictionary
from .pipeline import DcgTextPipeline, RuleBasedTextResolver
from .speech import synthesize_openai_compatible, synthesize_tone_wav, to_phonetic
from .worker import WorkerModelRequest


class DcgMcpAdapter:
    def __init__(self, dictionary_path: Path) -> None:
        self.generator = DynamicConlangGenerator(DictionaryStore(dictionary_path))
        schema_path = Path(__file__).resolve().parents[2] / "specs" / "mcp_tools.json"
        self.spec = json.loads(schema_path.read_text(encoding="utf-8"))

    def list_tools(self) -> list[dict[str, Any]]:
        return self.spec["tools"]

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
            if engine in {"openai", "auto", "worker"} and worker.provider == "openai_compatible":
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


def serve_stdio(adapter: DcgMcpAdapter, in_stream: IO[str], out_stream: IO[str]) -> None:
    for line in in_stream:
        message = line.strip()
        if not message:
            continue
        request_obj = None
        try:
            request_obj = json.loads(message)
            if not isinstance(request_obj, dict):
                raise ValueError("Request must be an object")
            if "id" not in request_obj:
                continue
            req_id = request_obj.get("id")
            method = request_obj.get("method")
            params = request_obj.get("params", {}) or {}
            if method == "initialize":
                supported_versions = ("2024-11-05", "2025-03-26")
                version = params["protocolVersion"]
                result = {
                    "protocolVersion": version if version in supported_versions else supported_versions[-1],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": adapter.spec["server"], "version": adapter.spec["version"]},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result: dict[str, Any] = {"tools": adapter.list_tools()}
            elif method == "tools/call":
                name = str(params["name"])
                arguments = params.get("arguments", {})
                if not isinstance(arguments, dict):
                    raise ValueError("tools/call arguments must be an object")
                payload = adapter.call_tool(name, arguments)
                result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}
            else:
                raise ValueError(f"Unsupported method: {method}")
            response = {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            response = {
                "jsonrpc": "2.0",
                "id": request_obj.get("id") if isinstance(request_obj, dict) else None,
                "error": {"code": -32000, "message": str(exc)},
            }
        out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
        out_stream.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DCG MCP stdio server")
    parser.add_argument("--dictionary", default="dictionary/lexicon.json")
    args = parser.parse_args()
    adapter = DcgMcpAdapter(Path(args.dictionary))
    serve_stdio(adapter, sys.stdin, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
