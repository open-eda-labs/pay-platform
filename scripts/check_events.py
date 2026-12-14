# /// script
# requires-python = ">=3.12"
# dependencies = ["jsonschema==4.23.0", "pyyaml==6.0.2"]
# ///
"""Confere o contrato dos eventos: cada valid.yaml passa no esquema, cada item de invalid.yaml é recusado,
as $defs de mesmo nome são iguais em todos os esquemas, e pastas, ce-type e stream.json listam os mesmos eventos."""

import json
import pathlib
import sys

import jsonschema
import yaml

events = pathlib.Path(__file__).resolve().parent.parent / "events"
fails = []
defs = {}
for schema_file in sorted(events.glob("*/schema.yaml")):
    d = schema_file.parent
    schema = yaml.safe_load(schema_file.read_text())
    cls = jsonschema.validators.validator_for(schema)
    cls.check_schema(schema)
    v = cls(schema)
    for name, body in schema.get("$defs", {}).items():
        if defs.setdefault(name, body) != body:
            fails.append(f"{d.name}/schema.yaml: $defs/{name} difere dos outros esquemas")
    for err in v.iter_errors(yaml.safe_load((d / "valid.yaml").read_text())):
        fails.append(f"{d.name}/valid.yaml: {err.message}")
    for i, case in enumerate(yaml.safe_load((d / "invalid.yaml").read_text())):
        if v.is_valid(case):
            fails.append(f"{d.name}/invalid.yaml[{i}]: aceito, devia ser recusado")
    print(f"{d.name}: ok" if not any(f.startswith(d.name + "/") for f in fails) else f"{d.name}: FALHOU")
folders = {d.parent.name for d in events.glob("*/schema.yaml")} - {"headers"}
ce_types = set(yaml.safe_load((events / "headers/schema.yaml").read_text())["properties"]["ce-type"]["enum"])
subjects = set(json.loads((events / "stream.json").read_text())["subjects"])
if not folders == ce_types == subjects:
    fails.append(f"eventos divergem: pastas {sorted(folders)}, ce-type {sorted(ce_types)}, stream {sorted(subjects)}")
print("\n".join(fails))
sys.exit(1 if fails else 0)
