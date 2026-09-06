from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .dcg import DictionaryStore, DynamicConlangGenerator
from .export import export_dictionary


def render_dictionary_html(entries: list[dict[str, str]]) -> str:
    rows = "\n".join(
        f"<tr><td>{e['term']}</td><td>{e['conlang']}</td></tr>" for e in entries
    )
    return f"""<!doctype html>
<html lang='ja'>
  <head>
    <meta charset='utf-8'>
    <title>DCG Dictionary</title>
    <style>
      body {{ font-family: sans-serif; margin: 2rem; }}
      table {{ border-collapse: collapse; width: 100%; }}
      th, td {{ border: 1px solid #ddd; padding: 0.5rem; text-align: left; }}
      .actions {{ margin: 1rem 0; }}
    </style>
  </head>
  <body>
    <h1>DCG Dictionary</h1>
    <div class='actions'>
      <a href='/api/v1/dictionary/export?format=csv'>CSV Export</a>
      |
      <a href='/api/v1/dictionary/export?format=tsv'>TSV Export</a>
    </div>
    <table>
      <thead><tr><th>term</th><th>conlang</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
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
            payload = json.dumps({"translation": translated}, ensure_ascii=False).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", payload

        if method == "GET" and path == "/api/v1/dictionary/export":
            fmt = query.get("format", ["csv"])[0]
            content = export_dictionary(self.generator.dictionary, fmt)
            ctype = "text/csv; charset=utf-8" if fmt == "csv" else "text/tab-separated-values; charset=utf-8"
            return HTTPStatus.OK, ctype, content.encode("utf-8")

        return HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not found"}'


class _Handler(BaseHTTPRequestHandler):
    app: DcgWebApp

    def do_GET(self) -> None:  # noqa: N802
        self._handle_request("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle_request("POST")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def _handle_request(self, method: str) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        content_length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(content_length) if content_length else b""

        status, content_type, payload = self.app.handle(method, parsed.path, query, body)
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run_server(host: str, port: int, dictionary_path: Path) -> None:
    app = DcgWebApp(dictionary_path)
    _Handler.app = app
    server = ThreadingHTTPServer((host, port), _Handler)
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
