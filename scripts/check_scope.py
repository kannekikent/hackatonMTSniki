"""Accidental cross-owner file changes guard, not an authorization system."""
import argparse
import subprocess

ROOTS = {"a": ("agent_core/",), "b": ("backend/", "frontend/", "infrastructure/"),
         "c": ("data_platform/", "benchmark/")}

def allowed(role, path):
    if role == "coord":
        return not any(path.startswith(root) for roots in ROOTS.values() for root in roots)
    return any(path.startswith(root) for root in ROOTS[role])

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--role", required=True, choices=[*ROOTS, "coord"])
    p.add_argument("--base", required=True)
    p.add_argument("--head", default="HEAD")
    a = p.parse_args()
    raw = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", f"{a.base}...{a.head}"])
    paths = [x.decode("utf-8", errors="surrogateescape") for x in raw.split(b"\0") if x]
    bad = [x for x in paths if not allowed(a.role, x)]
    if bad:
        print("Out of scope:", *bad, sep="\n")
        return 1
    print(f"Scope OK: {a.role}, {len(paths)} changed paths")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
