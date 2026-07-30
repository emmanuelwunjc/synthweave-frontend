"""Turn a JSON payload from the browser into real synthweave objects.

The demo runs the actual library, so something has to translate an untrusted
JSON document into `sw.Schema`, `sw.Pipeline`, and friends. That is this file
and only this file.

Two rules it follows:

1. No `eval`, no dynamic import, no attribute lookup by user-supplied name.
   Every kind the payload can name is a key in a dict defined here, so the
   payload can only reach constructors this module chose to expose.
2. Limits are checked before any object is built, so an oversized request is
   rejected in microseconds rather than after a long run.

A `DemoError` carries a message meant for the user's screen.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

import synthweave as sw

from presets import LIMITS


class DemoError(ValueError):
    """A payload problem worth showing the user verbatim."""


# --- provenance -------------------------------------------------------------

_ORIGINS: dict[str, Callable[..., sw.Tagged]] = {
    "user-provided": sw.user,
    "modeled": sw.modeled,
    "cited": sw.cited,
}


def tagged(raw: Any, *, what: str) -> Any:
    """Accept a bare value or `{"value":…, "origin":…, "note":…}`.

    Returning the bare value untouched is deliberate: synthweave tags an
    untagged value as user-provided itself, and doing it here too would just
    add a layer.
    """
    if not isinstance(raw, Mapping):
        return raw
    if "value" not in raw:
        raise DemoError(f"{what}: a tagged value needs a 'value' key")
    origin = raw.get("origin", "user-provided")
    if origin not in _ORIGINS:
        raise DemoError(f"{what}: unknown origin {origin!r}; use one of {sorted(_ORIGINS)}")
    note = raw.get("note")
    if origin == "cited":
        if not note:
            raise DemoError(f"{what}: a cited value needs a note naming the source")
        return sw.cited(raw["value"], note)
    return _ORIGINS[origin](raw["value"], note)


def plain(raw: Any) -> Any:
    """The underlying value of something that may or may not be tagged."""
    return raw["value"] if isinstance(raw, Mapping) and "value" in raw else raw


# --- column rules -----------------------------------------------------------


def _rule_constant(spec, path):
    return sw.Constant(_need(spec, "value", path))


def _rule_choice(spec, path):
    values = _need(spec, "values", path)
    if not isinstance(values, list) or not values:
        raise DemoError(f"{path}: choice needs a non-empty 'values' list")
    weights = spec.get("weights") or None
    return sw.Choice(values, weights)


def _rule_integer(spec, path):
    return sw.Integer(int(_need(spec, "low", path)), int(_need(spec, "high", path)))


def _rule_uniform(spec, path):
    return sw.Uniform(float(_need(spec, "low", path)), float(_need(spec, "high", path)))


def _rule_normal(spec, path):
    low = spec.get("low")
    high = spec.get("high")
    return sw.Normal(
        float(_need(spec, "mean", path)),
        float(_need(spec, "sd", path)),
        low=None if low is None else float(low),
        high=None if high is None else float(high),
    )


def _rule_conditional(spec, path):
    cases = _need(spec, "cases", path)
    if not isinstance(cases, Mapping) or not cases:
        raise DemoError(f"{path}: conditional needs a non-empty 'cases' object")
    built = {k: build_rule(v, f"{path}.cases.{k}") for k, v in cases.items()}
    default = spec.get("default")
    return sw.Conditional(
        _need(spec, "on", path),
        built,
        default=build_rule(default, f"{path}.default") if default else None,
    )


RULE_KINDS: dict[str, Callable[[Mapping, str], Any]] = {
    "constant": _rule_constant,
    "choice": _rule_choice,
    "integer": _rule_integer,
    "uniform": _rule_uniform,
    "normal": _rule_normal,
    "conditional": _rule_conditional,
}


def build_rule(spec: Any, path: str):
    if not isinstance(spec, Mapping):
        raise DemoError(f"{path}: expected a rule object, got {type(spec).__name__}")
    kind = spec.get("kind")
    if kind not in RULE_KINDS:
        raise DemoError(f"{path}: unknown rule kind {kind!r}; use one of {sorted(RULE_KINDS)}")
    return RULE_KINDS[kind](spec, path)


# --- grain ------------------------------------------------------------------


def _grain_per_entity(spec, path):
    return sw.PerEntity(_need(spec, "entity", path))


def _grain_per_period(spec, path):
    periods = _need(spec, "periods", path)
    if not isinstance(periods, list) or not periods:
        raise DemoError(f"{path}: per_period needs a non-empty 'periods' list")
    if len(periods) > LIMITS["max_periods"]:
        raise DemoError(
            f"{path}: {len(periods)} periods exceeds the demo limit of {LIMITS['max_periods']}"
        )
    return sw.PerPeriod(
        _need(spec, "entity", path),
        periods=periods,
        presence=tagged(spec.get("presence", 1.0), what=f"{path}.presence"),
    )


def _grain_per_event(spec, path):
    return sw.PerEvent(
        _need(spec, "entity", path),
        low=int(spec.get("low", 1)),
        high=int(spec.get("high", 5)),
    )


GRAIN_KINDS: dict[str, Callable[[Mapping, str], Any]] = {
    "per_entity": _grain_per_entity,
    "per_period": _grain_per_period,
    "per_event": _grain_per_event,
}


def build_grain(spec: Any, path: str):
    if not isinstance(spec, Mapping):
        raise DemoError(f"{path}: expected a grain object")
    kind = spec.get("kind")
    if kind not in GRAIN_KINDS:
        raise DemoError(f"{path}: unknown grain {kind!r}; use one of {sorted(GRAIN_KINDS)}")
    return GRAIN_KINDS[kind](spec, path)


# --- noise ------------------------------------------------------------------

NOISE_KINDS: dict[str, Any] = {"typo": sw.Typo, "ocr": sw.OCR, "missing": sw.Missing}


def build_noise(spec: Any):
    """`{table: {column: [{kind, rate}, …]}}` into an `sw.Noise`, or None."""
    if not spec:
        return None
    if not isinstance(spec, Mapping):
        raise DemoError("noise: expected an object keyed by table name")
    config: dict[str, dict[str, list]] = {}
    for table, columns in spec.items():
        if not isinstance(columns, Mapping):
            raise DemoError(f"noise.{table}: expected an object keyed by column name")
        built: dict[str, list] = {}
        for column, ops in columns.items():
            path = f"noise.{table}.{column}"
            if not isinstance(ops, list) or not ops:
                raise DemoError(f"{path}: expected a non-empty list of noise ops")
            built[column] = [_build_noise_op(op, f"{path}[{i}]") for i, op in enumerate(ops)]
        if built:
            config[table] = built
    return sw.Noise(config) if config else None


def _build_noise_op(spec: Any, path: str):
    if not isinstance(spec, Mapping):
        raise DemoError(f"{path}: expected a noise op object")
    kind = spec.get("kind")
    if kind not in NOISE_KINDS:
        raise DemoError(f"{path}: unknown noise kind {kind!r}; use one of {sorted(NOISE_KINDS)}")
    return NOISE_KINDS[kind](tagged(spec.get("rate", 0.0), what=f"{path}.rate"))


# --- structure sources ------------------------------------------------------


def build_structure(spec: Any):
    """Only `declared` and `prior` are reachable from the browser.

    `Empirical` needs real microdata, and accepting an uploaded frame is a
    different product than a demo, so it is deliberately absent here. The
    library supports it; this server does not expose it.
    """
    if not spec:
        return None
    kind = spec.get("kind", "declared")
    if kind == "declared":
        return sw.Declared()
    if kind == "prior":
        marginals = spec.get("marginals")
        if not isinstance(marginals, Mapping) or not marginals:
            raise DemoError("synthesizer.structure: prior needs a non-empty 'marginals' object")
        rows = min(int(spec.get("rows", 20_000)), 50_000)
        return sw.Prior(marginals, rows=rows)
    raise DemoError(
        f"synthesizer.structure: unknown kind {kind!r}; this demo exposes 'declared' and 'prior'"
    )


# --- schema and pipeline ----------------------------------------------------


def build_entity(spec: Any, path: str):
    if not isinstance(spec, Mapping):
        raise DemoError(f"{path}: expected an entity object")
    count = plain(spec.get("count"))
    if not isinstance(count, int) or count < 1:
        raise DemoError(f"{path}: count must be a positive integer")
    if count > LIMITS["max_entity_count"]:
        raise DemoError(
            f"{path}: count {count:,} exceeds the demo limit of "
            f"{LIMITS['max_entity_count']:,}. The library itself has no such limit."
        )
    attributes = spec.get("attributes") or {}
    if not isinstance(attributes, Mapping):
        raise DemoError(f"{path}.attributes: expected an object keyed by attribute name")
    identifiers = spec.get("identifiers") or []
    if not isinstance(identifiers, list):
        raise DemoError(f"{path}.identifiers: expected a list")
    return sw.Entity(
        _need(spec, "name", path),
        count=tagged(spec.get("count"), what=f"{path}.count"),
        attributes={
            name: build_rule(rule, f"{path}.attributes.{name}")
            for name, rule in attributes.items()
        },
        identifiers=[
            sw.Identifier(
                _need(i, "tag", f"{path}.identifiers[{n}]"),
                prefix=i.get("prefix", ""),
                digits=int(i.get("digits", 10)),
            )
            for n, i in enumerate(identifiers)
        ],
    )


def build_table(spec: Any, path: str):
    if not isinstance(spec, Mapping):
        raise DemoError(f"{path}: expected a table object")
    columns = spec.get("columns") or {}
    if not isinstance(columns, Mapping):
        raise DemoError(f"{path}.columns: expected an object keyed by column name")
    return sw.Table(
        _need(spec, "name", path),
        grain=build_grain(_need(spec, "grain", path), f"{path}.grain"),
        carry=list(spec.get("carry") or ()),
        identifiers=list(spec.get("identifiers") or ()),
        coverage=tagged(spec.get("coverage", 1.0), what=f"{path}.coverage"),
        columns={
            name: build_rule(rule, f"{path}.columns.{name}") for name, rule in columns.items()
        },
    )


def build_schema(payload: Mapping) -> sw.Schema:
    entities = payload.get("entities") or []
    tables = payload.get("tables") or []
    if not isinstance(entities, list) or not entities:
        raise DemoError("payload needs at least one entity")
    if not isinstance(tables, list) or not tables:
        raise DemoError("payload needs at least one table")
    if len(entities) > LIMITS["max_entities"]:
        raise DemoError(f"this demo accepts at most {LIMITS['max_entities']} entities")
    if len(tables) > LIMITS["max_tables"]:
        raise DemoError(f"this demo accepts at most {LIMITS['max_tables']} tables")
    return sw.Schema(
        entities=[build_entity(e, f"entities[{i}]") for i, e in enumerate(entities)],
        tables=[build_table(t, f"tables[{i}]") for i, t in enumerate(tables)],
        seed=payload.get("seed", 0),
    )


def build_synthesizer(spec: Any):
    if not spec or not spec.get("enabled"):
        return None
    columns = spec.get("columns") or []
    if not isinstance(columns, list) or not columns:
        raise DemoError("synthesizer: needs at least one column when enabled")
    fit_cap = spec.get("fit_cap")
    return sw.CARTSynthesizer(
        columns,
        tables=list(spec["tables"]) if spec.get("tables") else None,
        predictors=list(spec.get("predictors") or ()),
        structure=build_structure(spec.get("structure")),
        fit_cap=tagged(fit_cap, what="synthesizer.fit_cap") if fit_cap is not None else None,
    )


def chunk_size_of(payload: Mapping, override: int | None = None) -> int:
    raw = override if override is not None else payload.get("chunk_size", 100_000)
    try:
        size = int(raw)
    except (TypeError, ValueError):
        raise DemoError("chunk_size must be an integer") from None
    lo, hi = LIMITS["min_chunk_size"], LIMITS["max_chunk_size"]
    if not lo <= size <= hi:
        raise DemoError(f"chunk_size must be between {lo:,} and {hi:,}")
    return size


def build_pipeline(payload: Mapping, *, chunk_size: int | None = None) -> sw.Pipeline:
    """A configured `sw.Pipeline`. Raises `DemoError` on any payload problem."""
    schema = build_schema(payload)
    try:
        return sw.Pipeline(
            schema,
            synthesizer=build_synthesizer(payload.get("synthesizer")),
            noiser=build_noise(payload.get("noise")),
            chunk_size=chunk_size_of(payload, chunk_size),
        )
    except sw.SchemaError as exc:
        raise DemoError(f"schema is invalid: {exc}") from exc


def _need(spec: Mapping, key: str, path: str):
    if key not in spec:
        raise DemoError(f"{path}: missing required key {key!r}")
    return spec[key]
