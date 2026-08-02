# synthweave-frontend

A browser front end that runs the real
[synthweave](https://github.com/emmanuelwunjc/synthweave) pipeline. Nothing on
the page is a mock-up: the tables, the digests, the provenance record, and the
timings all come from the package executing on your machine.

```bash
pip install synthweave==0.2.0   # pinned: this is Alpha software, and this frontend
                                 # reaches into internal fields (result.tables,
                                 # pipeline.schema) that aren't a stable contract yet
python3 server.py                 # then open http://127.0.0.1:8420
python3 server.py 9000            # a different port
```

Developing the two side by side, without installing anything:

```bash
SYNTHWEAVE_SRC=../synthweave/src python3 server.py
```

No extra dependencies of its own. The server is `http.server` from the standard
library, so if `synthweave` imports, the demo runs. There is also a walkthrough
deck at [`deck.html`](deck.html); open it in a browser, no server needed.

## What it proves

The demo is built around the four claims the package makes that are easiest to
doubt, and it checks each against produced data rather than restating it.

| Tab | Claim | How the page checks it |
|---|---|---|
| **Linkage** | An entity's identifier is the same string in every table carrying it, with no lookup | Counts the overlap between every pair of tables sharing a tag, then shows the actual rows side by side |
| **Structure** | Declared `Conditional` rules put real inter-column structure into the no-real-data path | Group means for every conditionally-drawn column, taken after generation, synthesis, and noise |
| **Determinism** | `chunk_size` is a memory knob that cannot change output | Runs your config three times at chunk sizes 997, 5,000, and 100,000 and compares a sha256 over every table |
| **Provenance** | Every config value says where it came from | Prints the full record and highlights `result.unjustified()` |

`Tables` shows the output itself. `Pipeline` shows which stages ran and what
each one reported through `ctx.report(...)`.

## Files

| File | Role |
|---|---|
| `server.py` | Routes and HTTP plumbing. Holds no schema knowledge |
| `build.py` | The only place a JSON payload becomes synthweave objects |
| `report.py` | Turns a `PipelineResult` into the JSON the page renders |
| `presets.py` | Scenario data and the demo's size limits. Pure data, no logic |
| `static/` | `index.html`, `styles.css`, `app.js` |

The split matters for one reason: `build.py` is the trust boundary. It uses no
`eval`, no dynamic import, and no attribute lookup by user-supplied name. Every
rule kind, grain, noise op, and structure source the payload can name is a key
in a dict declared in that file, so a request can only reach constructors the
module chose to expose.

## API

```
GET  /api/presets     scenarios, limits, and what is in each stage registry
POST /api/run         run a config, return tables and every analysis panel
POST /api/verify      run the same config at three chunk sizes, compare digests
```

Both POST routes take the payload documented below and return JSON. A bad
payload returns 400 with an `error` string written for a human.

## Payload shape

The payload is a plain description of a schema plus the optional stages. It is
what the browser posts and what the presets in `presets.py` contain.

```jsonc
{
  "seed": 42,
  "chunk_size": 5000,

  "entities": [{
    "name": "student",
    "count": 20000,
    "attributes": {
      "education": {"kind": "choice", "values": ["HS", "College"], "weights": [0.6, 0.4]},
      "birth_year": {"kind": "integer", "low": 2002, "high": 2005}
    },
    "identifiers": [{"tag": "ssn", "prefix": "", "digits": 9}]
  }],

  "tables": [{
    "name": "wages",
    "grain": {"kind": "per_period", "entity": "student",
              "periods": [2020, 2021], "presence": 0.78},
    "carry": ["education"],
    "identifiers": ["ssn"],
    "coverage": 0.72,
    "columns": {
      "wage": {"kind": "conditional", "on": "education", "cases": {
        "HS":      {"kind": "normal", "mean": 38000, "sd": 9000, "low": 0},
        "College": {"kind": "normal", "mean": 64000, "sd": 18000, "low": 0}
      }}
    }
  }],

  "synthesizer": {"enabled": true, "columns": ["wage"], "tables": ["wages"],
                  "predictors": ["education"], "structure": {"kind": "declared"}},

  "noise": {"wages": {"wage": [{"kind": "missing", "rate": 0.08}]}}
}
```

**Rule kinds:** `constant`, `choice`, `integer`, `uniform`, `normal`, `conditional`.
**Grains:** `per_entity`, `per_period`, `per_event`.
**Noise kinds:** `typo`, `ocr`, `missing`.
**Structure sources:** `declared`, `prior`.

Any value that shapes the output can carry provenance instead of being bare:

```jsonc
"coverage": {"value": 0.72, "origin": "cited", "note": "NCES Table 219.10, retrieved 2026-07-29"}
```

`origin` is `user-provided`, `modeled`, or `cited`. A bare number is treated as
user-provided, exactly as the library treats it. Anything tagged `modeled`
shows up in the Provenance tab's audit list.

## Deliberate omissions

- **`Empirical` structure source.** It needs real microdata, and accepting an
  uploaded frame over HTTP is a different product than a demo. The library
  supports it; this server does not expose it.
- **`run_to()` and Parquet output.** The demo materializes in memory, which is
  the wrong path for the scale the library targets, but the right one for a
  page that has to render the result.
- **Size.** `presets.LIMITS` caps the population at 250,000 entities so a
  browser cannot ask this single-threaded server for a 40 million row run. The
  library has no such cap.

## Not a production server

It binds to localhost, it is single threaded per request, and it has no
authentication or rate limiting. It executes whatever schema you hand it, which
is the point. Do not put it on a public interface.
