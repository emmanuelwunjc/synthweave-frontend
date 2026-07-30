"""Demo data: preset scenarios and the limits the demo server enforces.

Pure data. No logic lives here. `build.py` turns these payloads into real
synthweave objects and `server.py` runs them, so a new scenario is a new dict
in `PRESETS` and nothing else.

A preset payload is exactly what the browser posts to `/api/run`, so the
"Load preset" button in the UI and a hand-written request are the same thing.
"""

# Guard rails, so a browser cannot ask the demo server for a 40 million row run.
LIMITS = {
    "max_entity_count": 250_000,
    "max_entities": 4,
    "max_tables": 6,
    "max_periods": 40,
    "preview_rows": 12,
    "min_chunk_size": 100,
    "max_chunk_size": 1_000_000,
}


PRESETS = {
    "linked_admin": {
        "label": "Linked administrative records",
        "blurb": (
            "Three agencies describing the same people. No input data. The tables "
            "join on identifiers nobody looked up."
        ),
        "payload": {
            "seed": 42,
            "chunk_size": 5_000,
            "entities": [
                {
                    "name": "student",
                    "count": 20_000,
                    "attributes": {
                        "education": {
                            "kind": "choice",
                            "values": ["HS diploma", "GED", "no credential"],
                            "weights": [0.83, 0.06, 0.11],
                        },
                        "birth_year": {"kind": "integer", "low": 2002, "high": 2005},
                        "county": {
                            "kind": "choice",
                            "values": ["Albany", "Bronx", "Erie", "Kings", "Queens"],
                        },
                    },
                    "identifiers": [
                        {"tag": "student_id", "prefix": "SID", "digits": 9},
                        {"tag": "ssn", "prefix": "", "digits": 9},
                    ],
                }
            ],
            "tables": [
                {
                    "name": "k12_cohort",
                    "grain": {"kind": "per_entity", "entity": "student"},
                    "carry": ["education", "birth_year", "county"],
                    "identifiers": ["student_id", "ssn"],
                    "coverage": 1.0,
                    "columns": {},
                },
                {
                    "name": "dol_wages",
                    "grain": {
                        "kind": "per_period",
                        "entity": "student",
                        "periods": [2020, 2021, 2022, 2023, 2024, 2025],
                        "presence": 0.78,
                    },
                    "carry": ["education"],
                    "identifiers": ["ssn"],
                    "coverage": {
                        "value": 0.72,
                        "origin": "modeled",
                        "note": "wage-file coverage, illustrative",
                    },
                    "columns": {
                        "annual_wage": {
                            "kind": "conditional",
                            "on": "education",
                            "cases": {
                                "HS diploma": {
                                    "kind": "normal",
                                    "mean": 41_000,
                                    "sd": 12_000,
                                    "low": 0,
                                },
                                "GED": {
                                    "kind": "normal",
                                    "mean": 33_000,
                                    "sd": 10_000,
                                    "low": 0,
                                },
                                "no credential": {
                                    "kind": "normal",
                                    "mean": 27_000,
                                    "sd": 9_000,
                                    "low": 0,
                                },
                            },
                        },
                        "employer_naics": {
                            "kind": "choice",
                            "values": ["44", "62", "72", "23", "54"],
                        },
                    },
                },
                {
                    "name": "dmv_records",
                    "grain": {"kind": "per_entity", "entity": "student"},
                    "carry": ["birth_year", "county"],
                    "identifiers": ["ssn"],
                    "coverage": 0.61,
                    "columns": {
                        "license_class": {
                            "kind": "choice",
                            "values": ["D", "DJ", "E"],
                            "weights": [0.8, 0.15, 0.05],
                        }
                    },
                },
            ],
            "synthesizer": {
                "enabled": True,
                "columns": ["annual_wage"],
                "tables": ["dol_wages"],
                "predictors": ["education"],
                "structure": {"kind": "declared"},
                "fit_cap": {
                    "value": 50_000,
                    "origin": "modeled",
                    "note": "illustrative cap for this demo",
                },
            },
            "noise": {
                "dol_wages": {
                    "annual_wage": [
                        {
                            "kind": "missing",
                            "rate": {
                                "value": 0.08,
                                "origin": "modeled",
                                "note": "employment gaps, unverified",
                            },
                        }
                    ]
                },
                "dmv_records": {"birth_year": [{"kind": "ocr", "rate": 0.018}]},
                "k12_cohort": {"ssn": [{"kind": "missing", "rate": 0.021}]},
            },
        },
    },
    "panel_only": {
        "label": "Bare panel, no synthesis, no noise",
        "blurb": (
            "The smallest useful config. One entity, one panel table, every "
            "optional stage off."
        ),
        "payload": {
            "seed": 7,
            "chunk_size": 5_000,
            "entities": [
                {
                    "name": "worker",
                    "count": 8_000,
                    "attributes": {
                        "sector": {
                            "kind": "choice",
                            "values": ["public", "private", "self-employed"],
                            "weights": [0.22, 0.68, 0.10],
                        }
                    },
                    "identifiers": [{"tag": "worker_id", "prefix": "W", "digits": 8}],
                }
            ],
            "tables": [
                {
                    "name": "quarterly_earnings",
                    "grain": {
                        "kind": "per_period",
                        "entity": "worker",
                        "periods": ["2024Q1", "2024Q2", "2024Q3", "2024Q4"],
                        "presence": 0.85,
                    },
                    "carry": ["sector"],
                    "identifiers": ["worker_id"],
                    "coverage": 1.0,
                    "columns": {
                        "earnings": {
                            "kind": "conditional",
                            "on": "sector",
                            "cases": {
                                "public": {"kind": "normal", "mean": 16_000, "sd": 3_000, "low": 0},
                                "private": {"kind": "normal", "mean": 14_500, "sd": 6_500, "low": 0},
                                "self-employed": {
                                    "kind": "normal",
                                    "mean": 11_000,
                                    "sd": 9_000,
                                    "low": 0,
                                },
                            },
                        }
                    },
                }
            ],
            "synthesizer": {"enabled": False},
            "noise": {},
        },
    },
    "events_dirty": {
        "label": "Event grain with heavy messiness",
        "blurb": (
            "Transactional records, a variable number per person, then typos "
            "and OCR confusions for a record-linkage benchmark."
        ),
        "payload": {
            "seed": 2026,
            "chunk_size": 4_000,
            "entities": [
                {
                    "name": "patient",
                    "count": 6_000,
                    "attributes": {
                        "surname": {
                            "kind": "choice",
                            "values": [
                                "Okonkwo",
                                "Rodriguez",
                                "Nakamura",
                                "Bergstrom",
                                "Adeyemi",
                                "Kowalski",
                            ],
                        },
                        "birth_year": {"kind": "integer", "low": 1945, "high": 2006},
                    },
                    "identifiers": [
                        {"tag": "mrn", "prefix": "MRN", "digits": 8},
                        {"tag": "ssn", "prefix": "", "digits": 9},
                    ],
                }
            ],
            "tables": [
                {
                    "name": "registry",
                    "grain": {"kind": "per_entity", "entity": "patient"},
                    "carry": ["surname", "birth_year"],
                    "identifiers": ["mrn", "ssn"],
                    "coverage": 1.0,
                    "columns": {},
                },
                {
                    "name": "encounters",
                    "grain": {"kind": "per_event", "entity": "patient", "low": 1, "high": 7},
                    "carry": ["surname", "birth_year"],
                    "identifiers": ["mrn"],
                    "coverage": 0.83,
                    "columns": {
                        "department": {
                            "kind": "choice",
                            "values": ["cardiology", "oncology", "primary care", "emergency"],
                            "weights": [0.18, 0.12, 0.5, 0.2],
                        },
                        "charge": {"kind": "uniform", "low": 90.0, "high": 4_800.0},
                    },
                },
            ],
            "synthesizer": {"enabled": False},
            "noise": {
                "encounters": {
                    "surname": [{"kind": "typo", "rate": 0.12}],
                    "birth_year": [{"kind": "ocr", "rate": 0.09}],
                    "mrn": [{"kind": "ocr", "rate": 0.04}],
                },
                "registry": {"ssn": [{"kind": "missing", "rate": 0.03}]},
            },
        },
    },
}
