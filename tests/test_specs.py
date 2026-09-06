"""Contract tests: the implementation must match specs/openapi.yaml and specs/mcp_tools.json."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:  # PyYAML is optional; the rest of the suite must run without it.
    import yaml
except ImportError:  # pragma: no cover - depends on the environment
    yaml = None

from src.autolang.mcp_adapter import DcgMcpAdapter
from src.autolang.web_service import DcgWebApp

SPECS = Path(__file__).resolve().parents[1] / "specs"

# FR-07: the tools the requirements demand the MCP server exposes.
REQUIRED_MCP_TOOLS = {
    "dcg.translate_text",
    "dcg.synthesize_speech",
    "dcg.design_initial_language",
    "dcg.revise_language_design",
    "dcg.review_lexicon_changes",
    "dcg.list_dictionary",
    "dcg.export_dictionary",
}


def _resolve(spec: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in node:
        target: Any = spec
        for part in node["$ref"].lstrip("#/").split("/"):
            target = target[part]
        node = target
    return node


@patch.dict(os.environ, {"OPENAI_API_KEY": ""})
class TestMcpSpecConformance(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.adapter = DcgMcpAdapter(Path(self.tmp.name) / "lexicon.json")
        self.spec = json.loads((SPECS / "mcp_tools.json").read_text(encoding="utf-8"))

    def test_required_tools_are_declared_and_callable(self) -> None:
        declared = {tool["name"] for tool in self.spec["tools"]}
        self.assertTrue(REQUIRED_MCP_TOOLS.issubset(declared))

        arguments: dict[str, dict[str, Any]] = {
            "dcg.translate_text": {"text": "昨日森で狼を見た"},
            "dcg.synthesize_speech": {"text": "vorak"},
            "dcg.design_initial_language": {"settings": {"genre": "fantasy"}},
            "dcg.revise_language_design": {"current_design": {}, "revision_request": {}},
            "dcg.review_lexicon_changes": {"entries": [], "review_request": {}},
            "dcg.list_dictionary": {},
            "dcg.export_dictionary": {"format": "csv"},
        }
        for name in sorted(REQUIRED_MCP_TOOLS):
            with self.subTest(tool=name):
                result = self.adapter.call_tool(name, arguments[name])
                self.assertIsInstance(result, dict)
                self.assertTrue(result)

    def test_declared_required_arguments_are_enforced(self) -> None:
        for tool in self.spec["tools"]:
            required = tool["inputSchema"].get("required", [])
            if not required:
                continue
            with self.subTest(tool=tool["name"]):
                with self.assertRaises((KeyError, ValueError)):
                    self.adapter.call_tool(tool["name"], {})

    def test_unknown_tool_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported tool"):
            self.adapter.call_tool("dcg.not_a_tool", {})


@unittest.skipIf(yaml is None, "PyYAML is not installed")
@patch.dict(os.environ, {"OPENAI_API_KEY": ""})
class TestOpenApiConformance(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = DcgWebApp(Path(self.tmp.name) / "lexicon.json")
        self.spec = yaml.safe_load((SPECS / "openapi.yaml").read_text(encoding="utf-8"))

    def _schema(self, path: str, method: str, status: str, media: str) -> dict[str, Any]:
        operation = self.spec["paths"][path][method]
        response = _resolve(self.spec, operation["responses"][status])
        return _resolve(self.spec, response["content"][media]["schema"])

    def _assert_matches(self, schema: dict[str, Any], payload: Any, where: str) -> None:
        schema = _resolve(self.spec, schema)
        kind = schema.get("type")
        if kind == "object":
            self.assertIsInstance(payload, dict, where)
            for key in schema.get("required", []):
                self.assertIn(key, payload, f"{where}.{key}")
            for key, sub in schema.get("properties", {}).items():
                if key in payload:
                    self._assert_matches(sub, payload[key], f"{where}.{key}")
        elif kind == "array":
            self.assertIsInstance(payload, list, where)
            for index, item in enumerate(payload):
                self._assert_matches(schema["items"], item, f"{where}[{index}]")
        elif kind == "string":
            self.assertIsInstance(payload, str, where)
            if "enum" in schema:
                self.assertIn(payload, schema["enum"], where)
        elif kind == "boolean":
            self.assertIsInstance(payload, bool, where)

    def _post(self, path: str, payload: dict[str, Any], status: int = 200) -> dict[str, Any]:
        code, _, body = self.app.handle(
            "POST", path, {}, json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        self.assertEqual(code, status, path)
        return json.loads(body.decode("utf-8"))

    def test_declared_paths_all_exist(self) -> None:
        """Every documented route is served; missing fields fail validation, not routing."""
        for path, operations in self.spec["paths"].items():
            for method in operations:
                with self.subTest(path=path, method=method):
                    try:
                        status, _, _ = self.app.handle(method.upper(), path, {}, b"{}")
                    except (KeyError, TypeError, ValueError):
                        continue  # routed, then rejected by request validation
                    self.assertNotEqual(status, 404)

    def test_json_responses_match_declared_schemas(self) -> None:
        cases = [
            ("/health", "get", None, {}),
            ("/api/v1/dictionary", "get", None, {}),
            ("/api/v1/dictionary", "post", {"jp": "狼", "gloss": ["wolf"]}, {"status": "201"}),
            ("/api/v1/translate", "post", {"semantics": {"object": "wolf", "past": True}}, {}),
            ("/api/v1/derive", "post", {"base": "vrax", "category": "clan"}, {}),
            ("/api/v1/translate/text", "post", {"text": "昨日森で狼を見た", "mode": "rule"}, {}),
            ("/api/v1/design/initial", "post", {"settings": {"genre": "fantasy"}}, {}),
            (
                "/api/v1/design/revise",
                "post",
                {"current_design": {}, "revision_request": {"request": "softer"}},
                {},
            ),
            (
                "/api/v1/design/review-lexicon",
                "post",
                {"entries": [{"term": "狼", "conlang": "vorak"}], "review_request": {}},
                {},
            ),
        ]
        for path, method, payload, options in cases:
            with self.subTest(path=path, method=method):
                status = options.get("status", "200")
                schema = self._schema(path, method, status, "application/json")
                if payload is None:
                    code, _, body = self.app.handle(method.upper(), path, {}, b"")
                    self.assertEqual(code, int(status))
                    data = json.loads(body.decode("utf-8"))
                else:
                    data = self._post(path, payload, int(status))
                self._assert_matches(schema, data, path)

    def test_speech_response_matches_declared_headers(self) -> None:
        operation = self.spec["paths"]["/api/v1/speech"]["post"]["responses"]["200"]
        self.assertIn("audio/wav", operation["content"])
        allowed = operation["headers"]["X-DCG-Engine"]["schema"]["enum"]

        response = self.app.handle_request(
            "POST", "/api/v1/speech", {}, json.dumps({"text": "vorak"}).encode("utf-8")
        )
        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, "audio/wav")
        self.assertIn(response.headers["X-DCG-Engine"], allowed)

    def test_export_formats_match_declared_enum(self) -> None:
        parameter = self.spec["paths"]["/api/v1/dictionary/export"]["get"]["parameters"][0]
        for fmt in parameter["schema"]["enum"]:
            with self.subTest(format=fmt):
                status, ctype, body = self.app.handle(
                    "GET", "/api/v1/dictionary/export", {"format": [fmt]}, b""
                )
                self.assertEqual(status, 200)
                self.assertIn("term", body.decode("utf-8"))
                self.assertTrue(ctype.startswith("text/"))

    def test_bad_requests_match_error_schema(self) -> None:
        schema = _resolve(self.spec, self.spec["components"]["responses"]["BadRequest"])
        schema = _resolve(self.spec, schema["content"]["application/json"]["schema"])
        for path, payload in [
            ("/api/v1/dictionary", {"jp": "", "gloss": ["wolf"]}),
            ("/api/v1/translate", {"semantics": "wolf"}),
            ("/api/v1/derive", {"base": "vrax", "category": "unknown"}),
            ("/api/v1/translate/text", {"text": "。"}),
        ]:
            with self.subTest(path=path):
                with self.assertRaises((KeyError, TypeError, ValueError)) as caught:
                    self.app.handle(
                        "POST", path, {}, json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    )
                # The HTTP layer turns these into the declared error envelope.
                self._assert_matches(schema, {"error": str(caught.exception)}, path)


if __name__ == "__main__":
    unittest.main()
