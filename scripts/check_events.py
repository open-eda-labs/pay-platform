# /// script
# requires-python = ">=3.12"
# dependencies = ["jsonschema[format]==4.23.0", "pyyaml==6.0.2"]
# ///
"""Confere o contrato dos eventos: cada valid.yaml passa no esquema, cada item de invalid.yaml é recusado."""

import pathlib
import sys

import jsonschema
import yaml

events = pathlib.Path(__file__).resolve().parent.parent / "events"
fails = []
for schema_file in sorted(events.glob("*/schema.yaml")):
    d = schema_file.parent
    schema = yaml.safe_load(schema_file.read_text())
    cls = jsonschema.validators.validator_for(schema)
    cls.check_schema(schema)
    v = cls(schema, format_checker=cls.FORMAT_CHECKER)  # format é só anotação sem o checker
    for err in v.iter_errors(yaml.safe_load((d / "valid.yaml").read_text())):
        fails.append(f"{d.name}/valid.yaml: {err.message}")
    for i, case in enumerate(yaml.safe_load((d / "invalid.yaml").read_text())):
        if v.is_valid(case):
            fails.append(f"{d.name}/invalid.yaml[{i}]: aceito, devia ser recusado")
    print(f"{d.name}: ok" if not any(f.startswith(d.name + "/") for f in fails) else f"{d.name}: FALHOU")
print("\n".join(fails))
sys.exit(1 if fails else 0)
