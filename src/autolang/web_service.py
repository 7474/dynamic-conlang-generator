from __future__ import annotations

import argparse
from html import escape
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .ai_client import OpenAICompatibleTextResolver
from .design_support import ConlangDesignSupport
from .dcg import DictionaryStore, DynamicConlangGenerator
from .export import export_dictionary
from .pipeline import DcgTextPipeline, RuleBasedTextResolver
from .speech import synthesize_openai_compatible, synthesize_tone_wav, to_phonetic
from .worker import WorkerModelRequest


def render_dictionary_html(entries: list[dict[str, str]]) -> str:
    rows = "\n".join(
        f"<tr><td>{escape(e['term'])}</td><td>{escape(e['conlang'])}</td></tr>" for e in entries
    )
    return f"""<!doctype html>
<html lang='ja'>
  <head>
    <meta charset='utf-8'>
    <title>DCG Dictionary</title>
    <style>
      body {{ font-family: sans-serif; margin: 2rem; }}
      table {{ border-collapse: collapse; width: 100%; margin-top: 1rem; }}
      th, td {{ border: 1px solid #ddd; padding: 0.5rem; text-align: left; }}
      .actions {{ margin: 1rem 0; }}
      textarea {{ width: 100%; min-height: 90px; }}
      .result {{ margin-top: 1rem; padding: 0.8rem; border: 1px solid #ddd; }}
    </style>
  </head>
  <body>
    <h1>DCG Dictionary</h1>
    <div class='actions'>
      <a href='/api/v1/dictionary/export?format=csv'>CSV Export</a>
      |
      <a href='/api/v1/dictionary/export?format=tsv'>TSV Export</a>
    </div>

    <h2>Translate Japanese Text</h2>
    <textarea id='src' placeholder='日本語の文章やセリフを入力'></textarea>
    <div class='actions'>
      <label>Worker model: <input id='workerModel' value='gpt-4o-mini' /></label>
      <button onclick='translateText()'>Translate</button>
      <button onclick='playAudio()'>Play Audio</button>
    </div>
    <div class='result'>
      <div><strong>Translation:</strong> <span id='translated'></span></div>
      <div><strong>Phonetic:</strong> <span id='phonetic'></span></div>
    </div>

    <h2>Dictionary</h2>
    <table>
      <thead><tr><th>term</th><th>conlang</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>

    <script>
      async function translateText() {{
        const text = document.getElementById('src').value;
        const model = document.getElementById('workerModel').value || 'gpt-4o-mini';
        const r = await fetch('/api/v1/translate/text', {{
          method: 'POST',
          headers: {{'content-type':'application/json'}},
          body: JSON.stringify({{
            text,
            mode:'worker',
            worker: {{provider: 'openai_compatible', model}}
          }})
        }});
        const j = await r.json();
        document.getElementById('translated').textContent = j.translation || '';
        document.getElementById('phonetic').textContent = j.phonetic || '';
      }}

      async function playAudio() {{
        const translated = document.getElementById('translated').textContent;
        const model = document.getElementById('workerModel').value || 'gpt-4o-mini';
        if (!translated) return;
        const r = await fetch('/api/v1/speech', {{
          method: 'POST',
          headers: {{'content-type':'application/json'}},
          body: JSON.stringify({{
            text: translated,
            engine: 'worker',
            worker: {{provider: 'openai_compatible', tts_model: model + '-tts'}}
          }})
        }});
        const b = await r.arrayBuffer();
        const blob = new Blob([b], {{type: 'audio/wav'}});
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        audio.play();
      }}
    </script>
  </body>
</html>"""


class DcgWebApp:
    def __init__(self, dictionary_path: Path) -> None:
        self.generator = DynamicConlangGenerator(DictionaryStore(dictionary_path))

    def _entries(self) -> list[dict[str, str]]:
        return [
            {"term": term, "conlang": conlang}
            for term, conlang in sorted(self.generator.dictionary.items())
        ]

    def _build_pipeline(self, mode: str, worker: WorkerModelRequest) -> tuple[DcgTextPipeline, str]:
        if mode in {"auto", "ai", "worker"} and worker.provider == "openai_compatible":
            try:
                return DcgTextPipeline(
                    self.generator, OpenAICompatibleTextResolver(worker.as_text_config())
                ), "ai"
            except Exception:
                return DcgTextPipeline(self.generator, RuleBasedTextResolver()), "rule"
        return DcgTextPipeline(self.generator, RuleBasedTextResolver()), "rule"

    def handle(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, str, bytes]:
        if method == "GET" and path == "/health":
            return HTTPStatus.OK, "application/json", b'{"status":"ok"}'

        if method == "GET" and path == "/":
            html = render_dictionary_html(self._entries())
            return HTTPStatus.OK, "text/html; charset=utf-8", html.encode("utf-8")

        if method == "GET" and path == "/api/v1/dictionary":
            payload = json.dumps({"entries": self._entries()}, ensure_ascii=False).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "POST" and path == "/api/v1/dictionary":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            generated = self.generator.register_term(data["jp"], data["gloss"])
            payload = json.dumps({"term": data["jp"], "conlang": generated}, ensure_ascii=False).encode("utf-8")
            return HTTPStatus.CREATED, "application/json; charset=utf-8", payload

        if method == "POST" and path == "/api/v1/translate":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            translated = self.generator.translate_semantics(data["semantics"])
            payload = json.dumps(
                {"translation": translated, "phonetic": to_phonetic(translated)}, ensure_ascii=False
            ).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "POST" and path == "/api/v1/derive":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            value = self.generator.derive_word(str(data["base"]), str(data["category"]))
            payload = json.dumps({"value": value}, ensure_ascii=False).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "POST" and path == "/api/v1/translate/text":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            pipeline, mode_used = self._build_pipeline(str(data.get("mode", "auto")), worker)
            try:
                result = pipeline.translate_text(str(data["text"]))
            except Exception:
                pipeline = DcgTextPipeline(self.generator, RuleBasedTextResolver())
                mode_used = "rule"
                result = pipeline.translate_text(str(data["text"]))
            result["phonetic"] = to_phonetic(result["translation"])
            result["mode_used"] = mode_used
            result["worker_provider"] = worker.provider
            result["worker_model"] = worker.model if mode_used == "ai" else "rule-based-fallback"
            payload = json.dumps(result, ensure_ascii=False).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "POST" and path == "/api/v1/speech":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            engine = str(data.get("engine", "local"))
            text = str(data["text"])
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            if engine in {"openai", "auto", "worker"} and worker.provider == "openai_compatible":
                try:
                    wav = synthesize_openai_compatible(text, worker.as_tts_config())
                except Exception:
                    wav = synthesize_tone_wav(text)
            else:
                wav = synthesize_tone_wav(text)
            return HTTPStatus.OK, "audio/wav", wav

        if method == "POST" and path == "/api/v1/design/initial":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.propose_initial_design(data["settings"])
            payload = json.dumps(
                {
                    "mode_used": result.mode_used,
                    "worker_provider": worker.provider,
                    "worker_model": worker.model,
                    "design": result.payload,
                },
                ensure_ascii=False,
            ).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "POST" and path == "/api/v1/design/revise":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.revise_design(data["current_design"], data["revision_request"])
            payload = json.dumps(
                {
                    "mode_used": result.mode_used,
                    "worker_provider": worker.provider,
                    "worker_model": worker.model,
                    "design": result.payload,
                },
                ensure_ascii=False,
            ).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "POST" and path == "/api/v1/design/review-lexicon":
            data: dict[str, Any] = json.loads(body.decode("utf-8"))
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.review_lexicon(data["entries"], data["review_request"])
            payload = json.dumps(
                {
                    "mode_used": result.mode_used,
                    "worker_provider": worker.provider,
                    "worker_model": worker.model,
                    "review": result.payload,
                },
                ensure_ascii=False,
            ).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "GET" and path == "/api/v1/dictionary/export":
            fmt = query.get("format", ["csv"])[0]
            content = export_dictionary(self.generator.dictionary, fmt)
            ctype = "text/csv; charset=utf-8" if fmt == "csv" else "text/tab-separated-values; charset=utf-8"
            return HTTPStatus.OK, ctype, content.encode("utf-8")

        return HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not found"}'


class _Handler(BaseHTTPRequestHandler):
    app: DcgWebApp
    max_body_size = 1024 * 1024
    timeout = 10

    def do_GET(self) -> None:  # noqa: N802
        self._handle_request("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle_request("POST")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def _handle_request(self, method: str) -> None:
        try:
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            lengths = self.headers.get_all("Content-Length", ["0"])
            if (
                len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                or self.headers.get("Transfer-Encoding") is not None
            ):
                raise ValueError("Invalid Content-Length or unsupported Transfer-Encoding")
            content_length = int(lengths[0])
            if content_length > self.max_body_size:
                status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
                content_type = "application/json; charset=utf-8"
                payload = b'{"error":"request body too large"}'
                self.close_connection = True
            else:
                body = self.rfile.read(content_length) if content_length else b""
                if len(body) != content_length:
                    raise ValueError("Incomplete request body")
                status, content_type, payload = self.app.handle(method, parsed.path, query, body)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            self.close_connection = True
            status = HTTPStatus.BAD_REQUEST
            content_type = "application/json; charset=utf-8"
            payload = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
        except TimeoutError:
            self.close_connection = True
            status = HTTPStatus.REQUEST_TIMEOUT
            content_type = "application/json; charset=utf-8"
            payload = b'{"error":"request body timed out"}'
        except Exception:
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            content_type = "application/json; charset=utf-8"
            payload = b'{"error":"internal server error"}'
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run_server(host: str, port: int, dictionary_path: Path) -> None:
    app = DcgWebApp(dictionary_path)
    _Handler.app = app
    server = HTTPServer((host, port), _Handler)
    server.serve_forever()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DCG web service")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--dictionary", default="dictionary/lexicon.json")
    args = parser.parse_args()

    run_server(args.host, args.port, Path(args.dictionary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
