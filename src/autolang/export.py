from __future__ import annotations

import csv
from io import StringIO
from typing import Dict, Iterable, Tuple


def dictionary_rows(dictionary: Dict[str, str]) -> Iterable[Tuple[str, str]]:
    for term in sorted(dictionary.keys()):
        yield term, dictionary[term]


def export_dictionary(dictionary: Dict[str, str], fmt: str) -> str:
    if fmt not in {"csv", "tsv"}:
        raise ValueError("format must be csv or tsv")

    delimiter = "," if fmt == "csv" else "\t"
    output = StringIO()
    writer = csv.writer(output, delimiter=delimiter)
    writer.writerow(["term", "conlang"])
    for term, conlang in dictionary_rows(dictionary):
        writer.writerow([term, conlang])
    return output.getvalue()
