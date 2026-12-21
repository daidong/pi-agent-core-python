"""Cached Codex WebSocket frames: Python against the pinned upstream adapter.

Both sides run the same turns against a scripted socket. The comparison covers every
frame sent (with previous_response_id and the input delta), which connection carried
it, and each turn's stop reason. Python omits the `stream` field from WebSocket frames;
that intentional difference is removed before comparing and reported.
"""

import asyncio
import json
from pathlib import Path
import subprocess
import sys

from pi_python import CancelToken, ModelCatalog, ModelRequest, message_from_dict
from pi_python.providers import HTTPTransport, OpenAICodexProvider
from pi_python.transcript import current_tools
from provider_conformance import catalog_for, from_pi
from bootstrap_followup_reference import verify_sources

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "compat/websocket-fixtures"
OPTIONS = {"sessionId": "session_id", "reasoning": "reasoning", "cacheRetention": "cache_retention"}


async def python_run(fixture, capture=None):
    from websockets.asyncio.server import serve

    sent = []
    connections = 0

    async def handle(socket):
        nonlocal connections
        connections += 1
        connection = connections
        async for raw in socket:
            sent.append({"connection": connection, "body": json.loads(raw)})
            for event in fixture["responses"][len(sent) - 1]:
                await socket.send(json.dumps(event))

    async with serve(handle, "127.0.0.1", 0) as server:
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        descriptor = fixture["model"]
        if capture:
            catalog = ModelCatalog.bundled()
            model = catalog.get("openai-codex", capture["model"])
            # The local scripted server stands in for the official endpoint.
            model.compat.update(codexUseInstructions=False, supportsToolCallStatus=True)
            catalog.register(model, replace=True)
            model_id = model.id
        else:
            catalog = catalog_for("openai-codex", descriptor)
            model_id = descriptor["id"]
        async with HTTPTransport(max_retries=0) as transport:
            provider = OpenAICodexProvider(
                api_key=fixture["api_key"],
                base_url=url,
                transport=transport,
                catalog=catalog,
            )
            options = {OPTIONS[k]: v for k, v in fixture["options"].items()}
            options["transport"] = "websocket-cached"
            messages, stops = [], []
            for i, turn in enumerate(fixture["turns"]):
                if capture:
                    settings = dict(capture["settings"][i])
                    options = {
                        "transport": "websocket-cached",
                        "session_id": fixture["options"]["sessionId"],
                        "max_tokens": settings.pop("maxTokens"),
                        **settings,
                    }
                messages += [message_from_dict(from_pi(m)) for m in turn]
                request = ModelRequest(messages, current_tools(messages), model_id, dict(options))
                events = [e async for e in provider.stream(request, CancelToken())]
                final = events[-1].message
                stops.append(final.stop_reason)
                messages.append(final)
    return {"sent": sent, "stops": stops}


def without_stream(run):
    return {
        **run,
        "sent": [
            {**frame, "body": {k: v for k, v in frame["body"].items() if k != "stream"}}
            for frame in run["sent"]
        ],
    }


def stream_fields(python, expected):
    return sorted(
        {"python" for f in python["sent"] if "stream" in f["body"]}
        | {"upstream" for f in expected.get("sent", []) if "stream" in f["body"]}
    )


def main():
    verify_sources()
    results = []
    for path in sorted(FIXTURES.glob("*.json")):
        fixture = json.loads(path.read_text())
        python = asyncio.run(python_run(fixture))
        upstream = subprocess.run(
            [
                "node",
                "--import",
                "./reference/register-followup.mjs",
                "./reference/websocket-runner.ts",
                str(path),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
        )
        expected = (
            json.loads(upstream.stdout) if upstream.returncode == 0 else {"error": upstream.stderr}
        )
        stream_field = stream_fields(python, expected)
        passed = upstream.returncode == 0 and without_stream(python) == without_stream(expected)
        results.append(
            {
                "fixture": path.name,
                "python": python,
                "upstream": expected,
                "stream_field_sent_by": stream_field,
                "passed": passed,
                "upstream_exit_code": upstream.returncode,
            }
        )
        print(path.name, "passed" if passed else "FAILED", flush=True)
    # Independently replay the recorded v1.10 scenario; leave both v1.4 runs intact.
    capture = json.loads((ROOT / "compat/cache-1.10.json").read_text())
    fixture = json.loads((FIXTURES / "codex-continuation-tool-loop.json").read_text())
    fixture["turns"].append(capture["extra"])
    fixture["responses"].append(fixture["responses"][-1])
    python = asyncio.run(python_run(fixture, capture))
    passed = without_stream(python) == without_stream(capture["websocket"])
    results.append(
        {
            "fixture": "cache-1.10.json",
            "source": capture["source"],
            "python": python,
            "upstream": capture["websocket"],
            "stream_field_sent_by": stream_fields(python, capture["websocket"]),
            "passed": passed,
        }
    )
    print("cache-1.10.json", "passed" if passed else "FAILED", flush=True)
    report = {
        "source_revision": "4a080252f06caf63a525d7873c5d94d3c23887e0",
        "scope": "cached Codex WebSocket frames, connection use and stop reasons over several turns; scripted socket, not a live service; the `stream` field is excluded and reported",
        "results": results,
        "status": "passed" if results and all(r["passed"] for r in results) else "failed",
    }
    (ROOT / "compat/results/websocket-conformance.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    return int(report["status"] != "passed")


if __name__ == "__main__":
    sys.exit(main())
