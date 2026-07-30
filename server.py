"""A small HTTP server that runs the real synthweave pipeline.

Standard library only, so the demo adds no dependency beyond what the package
already needs. It binds to localhost, it is single threaded, and it has no
authentication. It is a demo, not a service.

    python server.py                 # then open http://127.0.0.1:8420

Routes:

    GET  /                  the UI
    GET  /api/presets       preset scenarios and the demo's limits
    POST /api/run           run a schema, return tables and every panel
    POST /api/verify        run the same schema three ways, compare digests
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# synthweave lives in its own repo now, so the demo imports it like any other
# user would. SYNTHWEAVE_SRC points at a checkout's `src` directory, for
# running the demo against package changes that are not installed yet.
_source = os.environ.get("SYNTHWEAVE_SRC")
if _source:
    sys.path.insert(0, str(Path(_source).expanduser().resolve()))

import report  # noqa: E402
from build import DemoError, build_pipeline, chunk_size_of  # noqa: E402
from presets import LIMITS, PRESETS  # noqa: E402

try:
    import synthweave as sw  # noqa: E402
except ModuleNotFoundError as exc:  # pragma: no cover
    raise SystemExit(
        "synthweave is not importable, and this demo runs the real package rather "
        "than a mock of it.\n"
        "  pip install git+https://github.com/emmanuelwunjc/synthweave\n"
        "or, against a local checkout:\n"
        "  SYNTHWEAVE_SRC=../synthweave/src python3 server.py"
    ) from exc

STATIC = HERE / "static"
MAX_BODY = 512 * 1024
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}

# The chunk sizes /api/verify runs at. Wildly different on purpose: if any
# value depended on chunk boundaries, these would disagree.
VERIFY_CHUNKS = (997, 100_000)


def run_payload(payload: dict) -> dict:
    """Run one config and assemble everything the UI shows."""
    pipeline = build_pipeline(payload)
    started = time.perf_counter()
    result = pipeline.run()
    elapsed = time.perf_counter() - started

    total_rows = sum(len(df) for df in result.tables.values())
    return {
        "tables": {
            name: report.preview(df, LIMITS["preview_rows"])
            for name, df in result.tables.items()
        },
        "order": [t.name for t in pipeline.schema.tables],
        "metadata": _jsonable_metadata(result.metadata),
        "provenance": report.provenance_rows(result),
        "unjustified": sorted(result.unjustified()),
        "links": report.link_report(result, pipeline.schema),
        "structure": report.structure_report(result, pipeline.schema),
        "digest": report.digest(result.tables),
        "table_digests": report.table_digests(result.tables),
        "stages": {
            "generate": True,
            "synthesize": pipeline.synthesizer is not None,
            "link": pipeline.linker is not None,
            "noise": pipeline.noiser is not None,
        },
        "run": {
            "seed": pipeline.schema.seed,
            "chunk_size": pipeline.chunk_size,
            "rows": total_rows,
            "elapsed_ms": round(elapsed * 1000, 1),
            "rows_per_second": int(total_rows / elapsed) if elapsed > 0 else None,
            "version": sw.__version__,
        },
    }


def verify_payload(payload: dict) -> dict:
    """Run the same config three times and compare the output byte for byte.

    Twice at the requested chunk size proves determinism. Twice more at two
    very different chunk sizes proves chunk invariance, which is the property
    that makes `chunk_size` a memory knob rather than a result-changing dial.
    """
    requested = chunk_size_of(payload)
    runs = []
    for size in (requested, *VERIFY_CHUNKS):
        started = time.perf_counter()
        result = build_pipeline(payload, chunk_size=size).run()
        runs.append(
            {
                "chunk_size": size,
                "digest": report.digest(result.tables),
                "rows": sum(len(df) for df in result.tables.values()),
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        )

    digests = {r["digest"] for r in runs}
    return {
        "runs": runs,
        "identical": len(digests) == 1,
        "distinct_digests": len(digests),
        "chunk_sizes": [r["chunk_size"] for r in runs],
    }


def _jsonable_metadata(metadata: dict) -> dict:
    """Stage metadata contains numpy scalars, so round-trip it through report."""
    return {
        table: {
            stage: {key: _deep(value) for key, value in facts.items()}
            for stage, facts in stages.items()
        }
        for table, stages in metadata.items()
    }


def _deep(value):
    if isinstance(value, dict):
        return {str(k): _deep(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_deep(v) for v in value]
    return report._jsonable(value)


class Handler(BaseHTTPRequestHandler):
    server_version = f"synthweave-demo/{sw.__version__}"

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/presets":
            self._json(
                200,
                {
                    "presets": [
                        {"id": k, "label": v["label"], "blurb": v["blurb"], "payload": v["payload"]}
                        for k, v in PRESETS.items()
                    ],
                    "limits": LIMITS,
                    "version": sw.__version__,
                    "registered": {
                        kind: sw.available(kind)
                        for kind in ("generator", "synthesizer", "noiser", "linker", "structure")
                    },
                },
            )
            return
        self._static("index.html" if path == "/" else path.lstrip("/"))

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        handlers = {"/api/run": run_payload, "/api/verify": verify_payload}
        if path not in handlers:
            self._json(404, {"error": f"no route {path}"})
            return
        try:
            payload = self._body()
            self._json(200, handlers[path](payload))
        except DemoError as exc:
            self._json(400, {"error": str(exc), "kind": "config"})
        except (KeyError, ValueError, TypeError) as exc:
            self._json(400, {"error": f"{type(exc).__name__}: {exc}", "kind": "config"})
        except Exception as exc:  # noqa: BLE001 - a demo should show the traceback
            traceback.print_exc()
            self._json(500, {"error": f"{type(exc).__name__}: {exc}", "kind": "server"})

    # --- plumbing ---------------------------------------------------------

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            raise DemoError("request body is empty")
        if length > MAX_BODY:
            raise DemoError(f"request body over {MAX_BODY // 1024} KB")
        try:
            payload = json.loads(self.rfile.read(length))
        except json.JSONDecodeError as exc:
            raise DemoError(f"request body is not valid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise DemoError("request body must be a JSON object")
        return payload

    def _json(self, status: int, body: dict) -> None:
        raw = json.dumps(body, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _static(self, name: str) -> None:
        target = (STATIC / name).resolve()
        if not target.is_file() or STATIC.resolve() not in target.parents:
            self._json(404, {"error": f"no file {name}"})
            return
        raw = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"  {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}\n")


def main(host: str = "127.0.0.1", port: int = 8420) -> None:
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"synthweave {sw.__version__} demo on http://{host}:{port}  (ctrl-c to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8420)
