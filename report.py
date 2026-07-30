"""Turn a `PipelineResult` into the JSON the browser renders.

Everything here reads the public API only: `result.tables`, `result.metadata`,
`result.provenance`, `result.unjustified()`. Nothing reaches into a stage. If
this file ever needs a private attribute, that is a signal the library is
missing something, not a licence to reach in.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any, Mapping

import pandas as pd

MAX_CATEGORIES = 8  # beyond this a bar chart stops being readable


def digest(tables: Mapping[str, pd.DataFrame]) -> str:
    """A content hash over every table, stable across runs of the same config.

    This is what the determinism panel compares. CSV rather than a pandas
    hash because it is trivially explainable: the bytes a user would get if
    they wrote the tables to disk.
    """
    h = hashlib.sha256()
    for name in sorted(tables):
        h.update(name.encode())
        h.update(tables[name].to_csv(index=False).encode())
    return h.hexdigest()


def table_digests(tables: Mapping[str, pd.DataFrame]) -> dict[str, str]:
    return {
        name: hashlib.sha256(df.to_csv(index=False).encode()).hexdigest()[:12]
        for name, df in tables.items()
    }


def preview(df: pd.DataFrame, rows: int) -> dict[str, Any]:
    head = df.head(rows)
    return {
        "columns": [str(c) for c in df.columns],
        "rows": [[_jsonable(v) for v in row] for row in head.itertuples(index=False, name=None)],
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "dtypes": {str(c): str(t) for c, t in df.dtypes.items()},
    }


def provenance_rows(result) -> list[dict[str, Any]]:
    frame = result.provenance.to_frame()
    return [
        {
            "path": str(r.path),
            "value": _jsonable(r.value),
            "origin": str(r.origin),
            "note": None if r.note is None or (isinstance(r.note, float) and math.isnan(r.note)) else str(r.note),
        }
        for r in frame.itertuples(index=False)
    ]


def link_report(result, schema) -> list[dict[str, Any]]:
    """For each identifier tag, which tables carry it and how far they overlap.

    This is the claim the library makes most loudly, so the demo checks it
    against the produced data rather than restating it.
    """
    by_tag: dict[str, list[str]] = {}
    for table in schema.tables:
        for tag in table.identifiers:
            by_tag.setdefault(tag, []).append(table.name)

    out = []
    for tag, names in sorted(by_tag.items()):
        present = [n for n in names if n in result.tables and tag in result.tables[n].columns]
        sets = {n: set(result.tables[n][tag].dropna()) for n in present}
        entry: dict[str, Any] = {
            "tag": tag,
            "tables": present,
            "distinct": {n: len(s) for n, s in sets.items()},
            "pairs": [],
            "sample": [],
        }
        for i, left in enumerate(present):
            for right in present[i + 1 :]:
                shared = sets[left] & sets[right]
                smaller = min(len(sets[left]), len(sets[right])) or 1
                entry["pairs"].append(
                    {
                        "left": left,
                        "right": right,
                        "shared": len(shared),
                        "share_of_smaller": round(len(shared) / smaller, 4),
                    }
                )
        if len(present) >= 2:
            entry["sample"] = _matched_rows(result, present, tag)
        out.append(entry)
    return out


def _matched_rows(result, tables: list[str], tag: str, limit: int = 3) -> list[dict[str, Any]]:
    """A few identifier values with the row each table holds for them.

    Concrete beats abstract: an overlap count is a claim, a side-by-side row
    is the thing itself.
    """
    left, right = tables[0], tables[1]
    shared = sorted(set(result.tables[left][tag].dropna()) & set(result.tables[right][tag].dropna()))
    rows = []
    for value in shared[:limit]:
        entry = {"value": str(value), "rows": {}}
        for name in (left, right):
            df = result.tables[name]
            match = df.loc[df[tag] == value].head(1)
            if len(match):
                entry["rows"][name] = {
                    str(c): _jsonable(v) for c, v in match.iloc[0].to_dict().items()
                }
        rows.append(entry)
    return rows


def structure_report(result, schema) -> list[dict[str, Any]]:
    """Mean of each conditionally-drawn column, grouped by what it depends on.

    Reported pairs come from the schema, not from scanning the output for
    whatever two columns happen to look chartable. That distinction matters:
    the point of this panel is that a declared relationship survived
    generation, synthesis, and noise. Averaging two columns that were never
    related would produce a confident, meaningless chart.
    """
    out = []
    for table in schema.tables:
        df = result.tables.get(table.name)
        if df is None or df.empty:
            continue
        for measure, by in _declared_pairs(schema, table):
            if measure not in df.columns or by not in df.columns:
                continue
            rows = _group_means(df, measure, by)
            if len(rows) < 2:
                continue
            out.append(
                {
                    "table": table.name,
                    "measure": str(measure),
                    "by": str(by),
                    "rows": sorted(rows, key=lambda r: r["mean"], reverse=True),
                }
            )
    return out


def _declared_pairs(schema, table) -> list[tuple[str, str]]:
    """(column, what it is conditional on) for every Conditional in scope."""
    from synthweave import Conditional

    scopes = [table.columns, schema.entity(table.entity).attributes]
    return [
        (name, rule.on)
        for rules in scopes
        for name, rule in rules.items()
        if isinstance(rule, Conditional)
    ]


def _group_means(df: pd.DataFrame, measure: str, by: str) -> list[dict[str, Any]]:
    # Columns arrive as object dtype once noise has put `None` in them, so
    # coerce before aggregating rather than trusting the dtype.
    frame = pd.DataFrame(
        {by: df[by], measure: pd.to_numeric(df[measure], errors="coerce")}
    ).dropna(subset=[measure])
    if frame.empty or frame[by].nunique(dropna=True) > MAX_CATEGORIES:
        return []
    stats = frame.groupby(by)[measure]
    means, sizes = stats.mean(), stats.size()
    return [
        {"group": str(k), "mean": round(float(v), 2), "count": int(sizes[k])}
        for k, v in means.items()
    ]


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return None if math.isnan(value) else round(value, 4)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    item = getattr(value, "item", None)
    return _jsonable(item()) if callable(item) else str(value)
