"""Check every locked version for malicious or vulnerable releases.

pip-audit skips versions meant for another Python or system, so run alone it
misses them. This passes it every version in the lock.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

LOCK = Path(__file__).resolve().parent.parent / "requirements-lock.txt"
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;\\]+)")

# Only Python 3.8 and 3.9 get these. The fixed versions need a newer Python.
# Remove them when the SDK drops those versions.
ACCEPTED = {
    "black==24.8.0",
    "black==25.11.0",
    "pytest==8.3.5",
    "pytest==8.4.2",
    "requests==2.32.4",
    "requests==2.32.5",
    "setuptools==75.3.4",
    "setuptools==82.0.1",
    "urllib3==2.2.3",
    "urllib3==2.6.3",
    "wheel==0.45.1",
}


def batches(lock: str) -> list[list[str]]:
    """Split the pins so no batch names a package twice, which pip-audit rejects."""
    versions: dict[str, list[str]] = {}
    for line in lock.splitlines():
        if not line.strip() or line[0] in " #":
            continue
        pin = PIN.match(line)
        if pin is None:
            raise ValueError(f"not an exact version: {line}")
        found = versions.setdefault(pin[1].lower(), [])
        if pin[2] not in found:
            found.append(pin[2])
    count = max(map(len, versions.values()), default=0)
    return [
        [f"{name}=={found[i]}" for name, found in versions.items() if i < len(found)]
        for i in range(count)
    ]


def audit(batch: list[str]) -> dict[str, set[str]]:
    """Return the advisories for each affected version."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "requirements.txt")
        path.write_text("\n".join(batch) + "\n", encoding="utf-8")
        command = [sys.executable, "-m", "pip_audit", "-s", "osv", "-f", "json"]
        command += ["--disable-pip", "--no-deps", "-r", str(path)]
        result = subprocess.run(command, check=False, capture_output=True, text=True)
    if result.returncode not in (0, 1) or not result.stdout.strip():
        raise RuntimeError(f"pip-audit failed:\n{result.stderr}")
    packages = json.loads(result.stdout)["dependencies"]
    checked = {f"{p['name'].lower()}=={p['version']}" for p in packages if "vulns" in p}
    if checked != set(batch):
        raise RuntimeError(f"not checked: {sorted(set(batch) ^ checked)}")
    return {
        f"{p['name'].lower()}=={p['version']}": {
            name for v in p["vulns"] for name in (v["id"], *v["aliases"])
        }
        for p in packages
        if p["vulns"]
    }


def judge(affected: dict[str, set[str]]) -> tuple[list[str], list[str]]:
    """Return the problems, then the affected versions we accept."""
    problems, accepted = [], []
    for pin, names in sorted(affected.items()):
        if pin in ACCEPTED and not any(name.startswith("MAL-") for name in names):
            accepted.append(pin)
        else:
            problems.append(f"{pin}: {', '.join(sorted(names))}")
    unused = sorted(ACCEPTED - affected.keys())
    problems += [f"{pin}: remove it from ACCEPTED" for pin in unused]
    return problems, accepted


def main() -> int:
    pins = batches(LOCK.read_text(encoding="utf-8"))
    if not pins:
        print(f"{LOCK.name} has no versions to check", file=sys.stderr)
        return 1
    affected: dict[str, set[str]] = {}
    for batch in pins:
        affected.update(audit(batch))
    problems, accepted = judge(affected)
    for pin in accepted:
        print(f"accepted, vulnerable on Python 3.8 or 3.9: {pin}")
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"Checked {sum(map(len, pins))} locked versions: {len(problems)} problems")
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
