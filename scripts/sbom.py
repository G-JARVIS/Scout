"""One bill of materials for the whole of Scout, in SPDX (T3.20).

A supply-chain control rather than paperwork (LLM03): it is what makes "are we
affected?" a search instead of an afternoon. SPDX is the form the tools that answer
that question read. Worked out from what each package manager says is in the build,
so there is no fourth tool to trust.

    python scripts/sbom.py --version 0.3.0 --python python.txt --node node.json \\
        --rust rust.txt --out scout.spdx.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

Package = tuple[str, str, str]
"""Where it came from, its name and its version."""


def python_packages(exported: str) -> Iterator[Package]:
    """From `uv export`: `name==1.2.3 ; marker`, one to a line."""
    for line in exported.splitlines():
        found = re.match(r"([A-Za-z0-9._-]+)==([^\s;\\]+)", line)
        if found:
            yield "pypi", found.group(1).lower(), found.group(2)


def node_packages(listed: str) -> Iterator[Package]:
    """From `pnpm list --json`: a tree."""

    def walk(node: dict[str, Any]) -> Iterator[Package]:
        for name, child in node.get("dependencies", {}).items():
            yield "npm", name, child["version"]
            yield from walk(child)

    for project in json.loads(listed):
        yield from walk(project)


def rust_packages(tree: str) -> Iterator[Package]:
    """From `cargo tree --prefix none`: `name v1.2.3 (*)`. Scout's own has a path."""
    for line in tree.splitlines():
        found = re.fullmatch(r"(\S+) v(\S+)((?: \(proc-macro\))?(?: \(\*\))?)", line.strip())
        if found:
            yield "cargo", found.group(1), found.group(2)


def document(version: str, packages: Iterable[Package]) -> dict[str, Any]:
    """The SPDX 2.3 document for one version of Scout."""
    found = sorted(set(packages))
    missing = {"pypi", "npm", "cargo"} - {source for source, _, _ in found}
    if missing:
        raise ValueError(f"nothing was found for {', '.join(sorted(missing))}")

    entries = []
    for source, name, number in found:
        address = f"pkg:{source}/{quote(name, safe='/')}@{quote(number, safe='')}"
        entries.append(
            {
                "SPDXID": f"SPDXRef-{hashlib.sha256(address.encode()).hexdigest()[:16]}",
                "name": name,
                "versionInfo": number,
                "downloadLocation": "NOASSERTION",
                "filesAnalyzed": False,
                "externalRefs": [
                    {
                        "referenceCategory": "PACKAGE-MANAGER",
                        "referenceType": "purl",
                        "referenceLocator": address,
                    }
                ],
            }
        )
    scout = {
        "SPDXID": "SPDXRef-Scout",
        "name": "Scout",
        "versionInfo": version,
        "downloadLocation": f"https://github.com/G-JARVIS/Scout/releases/tag/v{version}",
        "filesAnalyzed": False,
        "licenseDeclared": "MIT",
    }
    contents = hashlib.sha256(json.dumps(entries).encode()).hexdigest()
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"Scout {version}",
        "documentNamespace": f"https://github.com/G-JARVIS/Scout/sbom/{version}/{contents[:32]}",
        "creationInfo": {
            "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "creators": ["Tool: scripts/sbom.py"],
        },
        "packages": [scout, *entries],
        "relationships": [
            {
                "spdxElementId": "SPDXRef-DOCUMENT",
                "relationshipType": "DESCRIBES",
                "relatedSpdxElement": "SPDXRef-Scout",
            },
            *(
                {
                    "spdxElementId": "SPDXRef-Scout",
                    "relationshipType": "DEPENDS_ON",
                    "relatedSpdxElement": entry["SPDXID"],
                }
                for entry in entries
            ),
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    for source in ("python", "node", "rust", "out"):
        parser.add_argument(f"--{source}", type=Path, required=True)
    options = parser.parse_args(argv)

    def text(path: Path) -> str:
        return path.read_text(encoding="utf-8-sig")

    made = document(
        options.version,
        [
            *python_packages(text(options.python)),
            *node_packages(text(options.node)),
            *rust_packages(text(options.rust)),
        ],
    )
    options.out.write_text(json.dumps(made, indent=1) + "\n", encoding="utf-8")
    print(f"{len(made['packages']) - 1} packages in {options.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
