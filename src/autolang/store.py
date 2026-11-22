"""Per-language storage on disk (docs/design.md 2.1).

    dictionary/<language_id>/language.json
    dictionary/<language_id>/lexicon.json
    dictionary/<language_id>/roots.json
    dictionary/<language_id>/designs/<version>.json
    dictionary/<language_id>/translations/<introduced_in>.jsonl

The legacy flat ``dictionary/lexicon.json`` is read as the ``default``
language and rewritten into the directory layout on the next save.
"""

from __future__ import annotations

from dataclasses import dataclass
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows does not ship fcntl
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Iterator

from .design import default_design, normalize_design
from .model import Entry, Lexicon, Root, TranslationRecord, dump_lexicon, parse_lexicon

DEFAULT_LANGUAGE_ID = "default"
_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def require_language_id_enabled() -> bool:
    return os.getenv("DCG_REQUIRE_LANGUAGE_ID", "") == "1"


def validate_language_id(language_id: str) -> str:
    if not isinstance(language_id, str) or not _ID_PATTERN.match(language_id):
        raise ValueError("language_id must match ^[a-z0-9][a-z0-9_-]{0,63}$")
    return language_id


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(text)
        tmp_path.replace(path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()


class _Lock:
    def __init__(self, path: Path) -> None:
        self.path = path

    def __enter__(self) -> "_Lock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("a", encoding="utf-8")
        if fcntl is not None:
            fcntl.flock(self._handle, fcntl.LOCK_EX)
        elif msvcrt is not None:  # pragma: no cover - Windows lock fallback
            try:
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_LOCK, 1)
            except OSError:
                pass
        return self

    def __exit__(self, *exc: Any) -> None:
        if fcntl is not None:
            fcntl.flock(self._handle, fcntl.LOCK_UN)
        elif msvcrt is not None:  # pragma: no cover - Windows unlock fallback
            try:
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        self._handle.close()


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^\w\-]+", "_", value.strip(), flags=re.UNICODE)
    return cleaned or "untitled"


@dataclass
class LanguageInfo:
    language_id: str
    name: str = ""
    parent_language_id: str | None = None
    derivation: dict[str, Any] | None = None
    current_design_version: int = 1
    historical_relation: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "language_id": self.language_id,
            "name": self.name,
            "parent_language_id": self.parent_language_id,
            "derivation": self.derivation or {"phonology_map": [], "suffix_map": {}},
            "current_design_version": self.current_design_version,
        }
        if self.historical_relation:
            data["historical_relation"] = self.historical_relation
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any], fallback_id: str) -> "LanguageInfo":
        return cls(
            language_id=str(data.get("language_id") or fallback_id),
            name=str(data.get("name", "")),
            parent_language_id=data.get("parent_language_id") or None,
            derivation=data.get("derivation") if isinstance(data.get("derivation"), dict) else None,
            current_design_version=int(data.get("current_design_version", 1)),
            historical_relation=str(data.get("historical_relation", "")),
        )


class LanguageStore:
    def __init__(self, root: Path, language_id: str = DEFAULT_LANGUAGE_ID) -> None:
        self.root = Path(root)
        self.language_id = validate_language_id(language_id)
        self.dir = self.root / self.language_id
        self.language_path = self.dir / "language.json"
        self.lexicon_path = self.dir / "lexicon.json"
        self.roots_path = self.dir / "roots.json"
        self.designs_dir = self.dir / "designs"
        self.translations_dir = self.dir / "translations"
        self.legacy_lexicon_path = self.root / "lexicon.json"

    # --- discovery ---------------------------------------------------------

    def exists(self) -> bool:
        return self.dir.is_dir() or (self.language_id == DEFAULT_LANGUAGE_ID and self.legacy_lexicon_path.exists())

    def uses_legacy_file(self) -> bool:
        return (
            self.language_id == DEFAULT_LANGUAGE_ID
            and not self.lexicon_path.exists()
            and self.legacy_lexicon_path.exists()
        )

    @staticmethod
    def list_languages(root: Path) -> list[str]:
        root = Path(root)
        found: set[str] = set()
        if root.is_dir():
            for child in root.iterdir():
                if child.is_dir() and (child / "lexicon.json").exists() or (child / "language.json").exists():
                    found.add(child.name)
            if (root / "lexicon.json").exists():
                found.add(DEFAULT_LANGUAGE_ID)
        return sorted(found)

    @classmethod
    def create(
        cls,
        root: Path,
        language_id: str,
        name: str = "",
        parent_language_id: str | None = None,
        derivation: dict[str, Any] | None = None,
        design: dict[str, Any] | None = None,
        historical_relation: str = "",
    ) -> "LanguageStore":
        store = cls(root, language_id)
        if store.dir.exists():
            raise ValueError(f"language already exists: {language_id}")
        if parent_language_id is not None:
            parent = cls(root, parent_language_id)
            if not parent.exists():
                raise ValueError(f"parent language does not exist: {parent_language_id}")
        info = LanguageInfo(
            language_id=language_id,
            name=name or language_id,
            parent_language_id=parent_language_id,
            derivation=derivation,
            historical_relation=historical_relation,
        )
        store.save_language(info)
        store.save_lexicon({})
        store.save_roots({})
        version = store.save_design(design if design is not None else default_design())
        info.current_design_version = version
        store.save_language(info)
        return store

    # --- language.json -----------------------------------------------------

    def load_language(self) -> LanguageInfo:
        if self.language_path.exists():
            data = json.loads(self.language_path.read_text(encoding="utf-8"))
            return LanguageInfo.from_dict(data, self.language_id)
        return LanguageInfo(language_id=self.language_id, name=self.language_id)

    def save_language(self, info: LanguageInfo) -> None:
        _atomic_write(self.language_path, json.dumps(info.to_dict(), ensure_ascii=False, indent=2) + "\n")

    def parent(self) -> "LanguageStore | None":
        info = self.load_language()
        if not info.parent_language_id:
            return None
        return LanguageStore(self.root, info.parent_language_id)

    # --- lexicon.json ------------------------------------------------------

    def load_lexicon(self) -> Lexicon:
        path = self.lexicon_path if self.lexicon_path.exists() else (
            self.legacy_lexicon_path if self.uses_legacy_file() else None
        )
        if path is None:
            return {}
        _, entries = parse_lexicon(path.read_text(encoding="utf-8"))
        return entries

    def save_lexicon(self, entries: Lexicon) -> None:
        with _Lock(self.dir / ".lexicon.lock"):
            _atomic_write(self.lexicon_path, dump_lexicon(self.language_id, entries))

    def update_lexicon(self, mutate) -> Lexicon:
        """Read-modify-write under the file lock. ``mutate(entries)`` edits in place."""
        with _Lock(self.dir / ".lexicon.lock"):
            entries = self.load_lexicon()
            mutate(entries)
            _atomic_write(self.lexicon_path, dump_lexicon(self.language_id, entries))
            return entries

    # --- roots.json --------------------------------------------------------

    def load_roots(self) -> dict[str, Root]:
        if not self.roots_path.exists():
            return {}
        data = json.loads(self.roots_path.read_text(encoding="utf-8"))
        roots = data.get("roots", data) if isinstance(data, dict) else {}
        return {str(form): Root.from_dict(raw) for form, raw in roots.items() if isinstance(raw, dict)}

    def save_roots(self, roots: dict[str, Root]) -> None:
        payload = {"roots": {form: root.to_dict() for form, root in sorted(roots.items())}}
        _atomic_write(self.roots_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    # --- designs -----------------------------------------------------------

    def design_versions(self) -> list[int]:
        if not self.designs_dir.is_dir():
            return []
        versions = []
        for path in self.designs_dir.glob("*.json"):
            if path.stem.isdigit():
                versions.append(int(path.stem))
        return sorted(versions)

    def load_design(self, version: int | None = None) -> dict[str, Any]:
        versions = self.design_versions()
        if not versions:
            return default_design()
        chosen = version if version is not None else self.load_language().current_design_version
        if chosen not in versions:
            chosen = versions[-1]
        raw = json.loads((self.designs_dir / f"{chosen}.json").read_text(encoding="utf-8"))
        raw["version"] = chosen
        return normalize_design(raw)

    def save_design(self, design: dict[str, Any]) -> int:
        """Store a design as the next version and make it current."""
        normalized = normalize_design(design)
        version = (self.design_versions() or [0])[-1] + 1
        normalized["version"] = version
        _atomic_write(self.designs_dir / f"{version}.json", json.dumps(normalized, ensure_ascii=False, indent=2) + "\n")
        info = self.load_language()
        info.current_design_version = version
        self.save_language(info)
        return version

    # --- translations ------------------------------------------------------

    def translations_path(self, introduced_in: str) -> Path:
        return self.translations_dir / f"{_safe_filename(introduced_in or 'untitled')}.jsonl"

    def append_translation(self, record: TranslationRecord) -> Path:
        path = self.translations_path(record.introduced_in)
        with _Lock(self.dir / ".translations.lock"):
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
        return path

    def save_translations(self, introduced_in: str, records: list[TranslationRecord]) -> Path:
        """Rewrite one episode file (used by retranslate)."""
        path = self.translations_path(introduced_in)
        with _Lock(self.dir / ".translations.lock"):
            _atomic_write(path, "".join(json.dumps(r.to_dict(), ensure_ascii=False) + "\n" for r in records))
        return path

    def next_translation_id(self) -> str:
        count = sum(1 for _ in self.iter_translations())
        return f"tr-{count + 1:06d}"

    def iter_translations(self, introduced_in: str | None = None) -> Iterator[TranslationRecord]:
        if not self.translations_dir.is_dir():
            return
        paths = [self.translations_path(introduced_in)] if introduced_in else sorted(self.translations_dir.glob("*.jsonl"))
        for path in paths:
            if not path.exists():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    yield TranslationRecord.from_dict(json.loads(line))

    # --- whole-language bundle --------------------------------------------

    def export_bundle(self) -> dict[str, Any]:
        return {
            "language": self.load_language().to_dict(),
            "designs": {str(v): self.load_design(v) for v in self.design_versions()},
            "lexicon": {term: entry.to_dict() for term, entry in sorted(self.load_lexicon().items())},
            "roots": {form: root.to_dict() for form, root in sorted(self.load_roots().items())},
            "translations": [record.to_dict() for record in self.iter_translations()],
        }

    @classmethod
    def import_bundle(cls, root: Path, bundle: dict[str, Any], language_id: str | None = None) -> "LanguageStore":
        info_data = bundle.get("language", {})
        chosen_id = language_id or str(info_data.get("language_id", ""))
        store = cls(root, chosen_id)
        if store.dir.exists():
            raise ValueError(f"language already exists: {chosen_id}")
        info = LanguageInfo.from_dict(dict(info_data, language_id=chosen_id), chosen_id)
        store.save_language(info)
        store.save_lexicon({term: Entry.from_dict(raw) for term, raw in (bundle.get("lexicon") or {}).items()})
        store.save_roots({form: Root.from_dict(raw) for form, raw in (bundle.get("roots") or {}).items()})
        for version in sorted(int(v) for v in (bundle.get("designs") or {})):
            design = normalize_design(bundle["designs"][str(version)])
            design["version"] = version
            _atomic_write(store.designs_dir / f"{version}.json", json.dumps(design, ensure_ascii=False, indent=2) + "\n")
        for raw in bundle.get("translations") or []:
            store.append_translation(TranslationRecord.from_dict(raw))
        store.save_language(info)
        return store
