"""Rebuild the selective snapshot from the released Python baseline and a pinned npm tarball."""

import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

INTEGRITY = "sha512-hLqgzg3X5kNHgNAHo38LX/er0U3nDpsoO/bWRpGu79LcHzXv95oN1kuGx3xJBBIOu4TdEWhbZ0os2Bz7DEon8g=="
SOURCE = "23b38e60d3506a7fefc2b31db65e680f4d7a8350"
BASE = "bb84290eacbcf60063fa1ad502c3dc9e4d8f4e86"


def main():
    path = Path(sys.argv[1])
    digest = base64.b64encode(hashlib.sha512(path.read_bytes()).digest()).decode()
    if "sha512-" + digest != INTEGRITY:
        raise ValueError("Unexpected pi-ai tarball")
    data = json.loads(
        subprocess.check_output(["git", "show", f"{BASE}:src/pi_python/data/models.json"])
    )
    rows = data["models"]
    current = {(r["provider"], r["id"]): r for r in rows}
    sources = []
    with tarfile.open(path) as archive:
        for provider in ["anthropic", "openai", "openai-codex"]:
            file = f"package/dist/providers/data/{provider}.json"
            raw = archive.extractfile(file).read()
            sources.append(
                {"provider": provider, "sha256": hashlib.sha256(raw).hexdigest(), "path": file}
            )
            for models in json.loads(raw).values():
                for row in models.values():
                    if row["type"] != "chat":
                        continue
                    key = (provider, row["id"])
                    if key not in current:
                        # RemoteProvider appends /responses, not Pi's /codex/responses.
                        if provider == "openai-codex":
                            row["baseUrl"] += "/codex"
                        rows.append(row)
                    elif provider == "openai-codex" and row["id"] in {
                        "gpt-6-astra",
                        "gpt-6-luna",
                        "gpt-6-sol",
                        "gpt-6.1-sol",
                    }:
                        current[key]["compat"]["supportsMidConvoEffort"] = row["compat"][
                            "supportsMidConvoEffort"
                        ]
                    elif key == ("anthropic", "claude-sonnet-5"):
                        current[key]["compat"]["supportsTemperature"] = row["compat"][
                            "supportsTemperature"
                        ]
                    elif key == ("openai", "gpt-daybreak-blue-latest"):
                        current[key]["cost"] = row["cost"]
    prior = data["provenance"]
    data["provenance"] = {
        "source": "Pi v1.10.0 selective chat snapshot over pi-python 0.12.1; retained legacy IDs, GPT tool flags and DeepSeek Responses",
        "captured": "2026-12-21",
        "upstream_commit": SOURCE,
        "files": sources,
        "followup": {
            "source": "@earendil-works/pi-ai@1.10.0",
            "commit": SOURCE,
            "integrity": INTEGRITY,
            "files": sources,
            "tarball": "https://registry.npmjs.org/@earendil-works/pi-ai/-/pi-ai-1.10.0.tgz",
            "retained": "All previous records except selected effort, temperature and cost fields. New Codex base URLs include /codex.",
        },
        "retained_baseline": prior,
    }
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
