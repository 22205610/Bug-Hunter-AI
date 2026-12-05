"""Static sanity check of docker-compose.yml (useful where Docker is not installed).

Checks: expected services exist, every depends_on target exists and has a healthcheck
(in compose or in its Dockerfile), and every build context has a Dockerfile.
"""

import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = {"postgres", "redis", "backend", "worker", "demo-site", "frontend"}


def main(compose_file: Path = ROOT / "docker-compose.yml") -> int:
    compose = yaml.safe_load(compose_file.read_text())
    services: dict[str, dict[str, Any]] = compose["services"]
    errors: list[str] = []

    if set(services) != EXPECTED:
        errors.append(f"services {sorted(services)} != expected {sorted(EXPECTED)}")

    def build_context(svc: dict[str, Any]) -> Path | None:
        build = svc.get("build")
        if build is None:
            return None
        return ROOT / (build if isinstance(build, str) else build["context"])

    def has_healthcheck(name: str) -> bool:
        svc = services[name]
        if "healthcheck" in svc:
            return True
        ctx = build_context(svc)
        return ctx is not None and "HEALTHCHECK" in (ctx / "Dockerfile").read_text()

    for name, svc in services.items():
        ctx = build_context(svc)
        if ctx is not None and not (ctx / "Dockerfile").is_file():
            errors.append(f"{name}: missing {ctx / 'Dockerfile'}")
        for dep, cond in (svc.get("depends_on") or {}).items():
            if dep not in services:
                errors.append(f"{name}: depends on unknown service {dep}")
            elif cond.get("condition") == "service_healthy" and not has_healthcheck(dep):
                errors.append(f"{name}: waits for {dep} to be healthy but it has no healthcheck")

    for e in errors:
        print("ERROR:", e)
    if not errors:
        print(f"docker-compose.yml OK ({len(services)} services)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve()) if len(sys.argv) > 1 else main())
