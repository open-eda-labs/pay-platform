# /// script
# requires-python = ">=3.13"
# dependencies = ["pyyaml==6.0.3"]
# ///
"""Valida um caso da bancada (docs/bancada.md): defeito, referência, remendo óbvio e pista.

Uso: uv run bench/check_case.py bench/cases/<caso> [<caso> ...]
Os serviços ficam clonados lado a lado com o pay-platform (SERVICES_DIR muda isso).
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

SERVICES = Path(os.environ.get("SERVICES_DIR", Path(__file__).resolve().parents[2]))


def sh(cmd: str, cwd: Path) -> bool:
    print(f"  $ {cmd}", flush=True)
    return subprocess.run(cmd, shell=True, cwd=cwd).returncode == 0


def prepare(wt: Path, case: Path, cfg: dict, *patches: str, hidden: bool) -> None:
    subprocess.run(["git", "checkout", "--quiet", "--force", cfg["base"]], cwd=wt, check=True)
    subprocess.run(["git", "clean", "-fdxq", "-e", "target/"], cwd=wt, check=True)  # target/: cache do build
    for p in patches:
        subprocess.run(["git", "apply", str(case / p)], cwd=wt, check=True)
    if hidden:
        shutil.copytree(case / "hidden", wt / cfg["tests"]["hidden_dest"], dirs_exist_ok=True)


def clueless(case: Path, words: list[str]) -> list[str]:
    added = [l[1:].lower() for l in (case / "defect.patch").read_text().splitlines()
             if l.startswith("+") and not l.startswith("+++")]
    return [w for w in words if any(w.lower() in l for l in added)]


def check(case: Path) -> bool:
    cfg = yaml.safe_load((case / "case.yaml").read_text())
    tests = cfg["tests"]
    svc = SERVICES / cfg["service"]
    wt = Path(tempfile.mkdtemp(prefix=f"case-{cfg['id']}-"))
    subprocess.run(["git", "worktree", "add", "--quiet", "--detach", str(wt), cfg["base"]], cwd=svc, check=True)
    results = {}
    try:
        print(f"== {case.name}: com defeito")
        prepare(wt, case, cfg, "defect.patch", hidden=False)
        results["visíveis verdes com defeito"] = sh(tests["visible"], wt)
        prepare(wt, case, cfg, "defect.patch", hidden=True)
        results["oculto vermelho com defeito"] = not sh(tests["hidden"], wt)

        print(f"== {case.name}: referência")
        prepare(wt, case, cfg, "defect.patch", "fix.patch", hidden=True)
        results["visíveis verdes com referência"] = sh(tests["visible"], wt)
        results["oculto verde com referência"] = sh(tests["hidden"], wt)

        print(f"== {case.name}: remendo óbvio")
        prepare(wt, case, cfg, "defect.patch", "naive.patch", hidden=True)
        results["oculto vermelho com remendo"] = not sh(tests["hidden"], wt)

        found = clueless(case, cfg.get("forbidden", []))
        results[f"sem pista no defeito {found or ''}".strip()] = not found
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=svc, check=True)
    for name, ok in results.items():
        print(f"{'ok  ' if ok else 'FALHA'} {case.name}: {name}")
    return all(results.values())


if __name__ == "__main__":
    sys.exit(0 if all([check(Path(c).resolve()) for c in sys.argv[1:]]) else 1)
