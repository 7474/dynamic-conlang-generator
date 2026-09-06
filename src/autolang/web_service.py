from __future__ import annotations

import argparse
from dataclasses import dataclass, field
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
from .speech import synthesize_with_fallback, to_phonetic
from .worker import WorkerModelRequest

JSON_CONTENT_TYPE = "application/json; charset=utf-8"


@dataclass
class Response:
    status: int
    content_type: str
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


def _json_response(payload: dict[str, Any], status: int = HTTPStatus.OK) -> Response:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return Response(int(status), JSON_CONTENT_TYPE, body)


def _require_object(data: Any, name: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"{name} must be an object")
    return data


def _require_list(data: Any, name: str) -> list[Any]:
    if not isinstance(data, list):
        raise ValueError(f"{name} must be an array")
    return data


def _require_text(data: Any, name: str) -> str:
    if not isinstance(data, str) or not data.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return data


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
      .error {{ color: #b00020; }}
      .meta {{ color: #666; font-size: 0.9em; }}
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
      <label>Mode:
        <select id='mode'>
          <option value='auto'>auto (AI優先 / 失敗時ルール)</option>
          <option value='ai'>ai</option>
          <option value='rule'>rule</option>
        </select>
      </label>
      <label>Worker model: <input id='workerModel' value='gpt-4o-mini' /></label>
      <button onclick='translateText()'>Translate</button>
      <button onclick='playAudio()'>Play Audio</button>
    </div>
    <div class='result'>
      <div><strong>Translation:</strong> <span id='translated'></span></div>
      <div><strong>Phonetic:</strong> <span id='phonetic'></span></div>
      <div class='meta'><strong>Mode:</strong> <span id='modeUsed'></span>
        <strong>Engine:</strong> <span id='engineUsed'></span></div>
      <div><strong>Added terms:</strong> <span id='addedTerms'></span></div>
      <div class='error' id='error'></div>
    </div>

    <h2>Dictionary</h2>
    <table>
      <thead><tr><th>term</th><th>conlang</th></tr></thead>
      <tbody id='dictBody'>{rows}</tbody>
    </table>

    <script>
      function setText(id, value) {{
        document.getElementById(id).textContent = value;
      }}

      async function refreshDictionary() {{
        const r = await fetch('/api/v1/dictionary');
        if (!r.ok) return;
        const j = await r.json();
        const body = document.getElementById('dictBody');
        body.replaceChildren();
        for (const entry of j.entries || []) {{
          const tr = document.createElement('tr');
          const term = document.createElement('td');
          term.textContent = entry.term;
          const conlang = document.createElement('td');
          conlang.textContent = entry.conlang;
          tr.append(term, conlang);
          body.append(tr);
        }}
      }}

      async function translateText() {{
        setText('error', '');
        const text = document.getElementById('src').value;
        const mode = document.getElementById('mode').value;
        const model = document.getElementById('workerModel').value || 'gpt-4o-mini';
        const r = await fetch('/api/v1/translate/text', {{
          method: 'POST',
          headers: {{'content-type':'application/json'}},
          body: JSON.stringify({{
            text,
            mode,
            worker: {{provider: 'openai_compatible', model}}
          }})
        }});
        const j = await r.json();
        if (!r.ok) {{
          setText('error', j.error || 'translation failed');
          return;
        }}
        setText('translated', j.translation || '');
        setText('phonetic', j.phonetic || '');
        setText('modeUsed', j.mode_used || '');
        setText('addedTerms', (j.added_terms || []).map(t => t.term + '=' + t.conlang).join(', '));
        await refreshDictionary();
      }}

      async function playAudio() {{
        setText('error', '');
        const translated = document.getElementById('translated').textContent;
        const model = document.getElementById('workerModel').value || 'gpt-4o-mini';
        if (!translated) {{
          setText('error', '先に翻訳してください');
          return;
        }}
        const r = await fetch('/api/v1/speech', {{
          method: 'POST',
          headers: {{'content-type':'application/json'}},
          body: JSON.stringify({{
            text: translated,
            engine: 'auto',
            worker: {{provider: 'openai_compatible', tts_model: model + '-tts'}}
          }})
        }});
        if (!r.ok) {{
          setText('error', 'speech synthesis failed');
          return;
        }}
        setText('engineUsed', r.headers.get('X-DCG-Engine') || '');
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
        """Backwards-compatible entry point returning (status, content_type, body)."""
        response = self.handle_request(method, path, query, body)
        return response.status, response.content_type, response.body

    def handle_request(
        self, method: str, path: str, query: dict[str, list[str]], body: bytes
    ) -> Response:
        if method == "GET" and path == "/health":
            return Response(int(HTTPStatus.OK), "application/json", b'{"status":"ok"}')

        if method == "GET" and path == "/":
            html = render_dictionary_html(self._entries())
            return Response(int(HTTPStatus.OK), "text/html; charset=utf-8", html.encode("utf-8"))

        if method == "GET" and path == "/api/v1/dictionary":
            return _json_response({"entries": self._entries()})

        if method == "POST" and path == "/api/v1/dictionary":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            generated = self.generator.register_term(data["jp"], data["gloss"])
            return _json_response(
                {"term": data["jp"], "conlang": generated}, HTTPStatus.CREATED
            )

        if method == "POST" and path == "/api/v1/translate":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            semantics = _require_object(data["semantics"], "semantics")
            translated = self.generator.translate_semantics(semantics)
            return _json_response(
                {"translation": translated, "phonetic": to_phonetic(translated)}
            )

        if method == "POST" and path == "/api/v1/derive":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            value = self.generator.derive_word(str(data["base"]), str(data["category"]))
            return _json_response({"value": value})

        if method == "POST" and path == "/api/v1/translate/text":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            text = _require_text(data["text"], "text")
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            pipeline, mode_used = self._build_pipeline(str(data.get("mode", "auto")), worker)
            try:
                result = pipeline.translate_text(text)
            except Exception:
                pipeline = DcgTextPipeline(self.generator, RuleBasedTextResolver())
                mode_used = "rule"
                result = pipeline.translate_text(text)
            result["phonetic"] = to_phonetic(result["translation"])
            result["mode_used"] = mode_used
            result["worker_provider"] = worker.provider
            result["worker_model"] = worker.model if mode_used == "ai" else "rule-based-fallback"
            return _json_response(result)

        if method == "POST" and path == "/api/v1/speech":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            engine = str(data.get("engine", "local"))
            text = _require_text(data["text"], "text")
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            wav, engine_used = synthesize_with_fallback(
                text, engine, worker.tts_config_or_none()
            )
            return Response(
                int(HTTPStatus.OK),
                "audio/wav",
                wav,
                {"X-DCG-Engine": engine_used},
            )

        if method == "POST" and path == "/api/v1/design/initial":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.propose_initial_design(_require_object(data["settings"], "settings"))
            return _json_response(
                {
                    "mode_used": result.mode_used,
                    "worker_provider": worker.provider,
                    "worker_model": worker.model,
                    "design": result.payload,
                }
            )

        if method == "POST" and path == "/api/v1/design/revise":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.revise_design(
                _require_object(data["current_design"], "current_design"),
                _require_object(data["revision_request"], "revision_request"),
            )
            return _json_response(
                {
                    "mode_used": result.mode_used,
                    "worker_provider": worker.provider,
                    "worker_model": worker.model,
                    "design": result.payload,
                }
            )

        if method == "POST" and path == "/api/v1/design/review-lexicon":
            data = _require_object(json.loads(body.decode("utf-8")), "body")
            worker = WorkerModelRequest.from_dict(data.get("worker"))
            support = ConlangDesignSupport(worker)
            result = support.review_lexicon(
                _require_list(data["entries"], "entries"),
                _require_object(data["review_request"], "review_request"),
            )
            return _json_response(
                {
                    "mode_used": result.mode_used,
                    "worker_provider": worker.provider,
                    "worker_model": worker.model,
                    "review": result.payload,
                }
            )

        if method == "GET" and path == "/api/v1/dictionary/export":
            fmt = query.get("format", ["csv"])[0]
            content = export_dictionary(self.generator.dictionary, fmt)
            ctype = "text/csv; charset=utf-8" if fmt == "csv" else "text/tab-separated-values; charset=utf-8"
            return Response(int(HTTPStatus.OK), ctype, content.encode("utf-8"))

        return Response(int(HTTPStatus.NOT_FOUND), "application/json", b'{"error":"not found"}')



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
        extra_headers: dict[str, str] = {}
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
                content_type = JSON_CONTENT_TYPE
                payload = b'{"error":"request body too large"}'
                self.close_connection = True
            else:
                body = self.rfile.read(content_length) if content_length else b""
                if len(body) != content_length:
                    raise ValueError("Incomplete request body")
                response = self.app.handle_request(method, parsed.path, query, body)
                status = response.status
                content_type = response.content_type
                payload = response.body
                extra_headers = response.headers
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            self.close_connection = True
            status = HTTPStatus.BAD_REQUEST
            content_type = JSON_CONTENT_TYPE
            payload = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
        except TimeoutError:
            self.close_connection = True
            status = HTTPStatus.REQUEST_TIMEOUT
            content_type = JSON_CONTENT_TYPE
            payload = b'{"error":"request body timed out"}'
        except Exception:
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            content_type = JSON_CONTENT_TYPE
            payload = b'{"error":"internal server error"}'
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for name, value in extra_headers.items():
            self.send_header(name, value)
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
