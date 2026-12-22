"""
Point backend/.env at Cloud SQL, or back at Supabase (deploy/gcp/deploy.sh
runs this).

    python3 deploy/gcp/switch_env.py to-cloudsql backend/.env URL_FILE
    python3 deploy/gcp/switch_env.py to-supabase backend/.env
    python3 deploy/gcp/switch_env.py set backend/.env NAME=VALUE...

The Supabase address is kept in the same file as SUPABASE_DATABASE_URL,
which split_env.py never sends to the API. Values are never printed.
"""

import os
import re
import sys
from pathlib import Path

LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_]\w*)\s*=")


def rewrite(env_file: Path, changes: dict) -> None:
    """Set each name to its value (None removes it); every other line stays."""
    lines, left = [], {name: value for name, value in changes.items() if value is not None}

    for line in env_file.read_text(encoding="utf-8").splitlines():
        match = LINE.match(line)

        if not match or match.group(1) not in changes:
            lines.append(line)
        elif match.group(1) in left:
            lines.append(f"{match.group(1)}={left.pop(match.group(1))}")

    lines += [f"{name}={value}" for name, value in left.items()]

    # Written beside the file and swapped in, so a crash can't leave half of it
    new = env_file.with_name(env_file.name + ".new")
    new.touch(mode=0o600)
    new.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(new, env_file)


def main(action: str, env_file: str, *rest: str) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from split_env import parse

    path = Path(env_file)
    values = parse(path)

    if action == "to-cloudsql":
        if "/cloudsql/" in values["DATABASE_URL"]:
            sys.exit(f"{env_file} already points at Cloud SQL")

        rewrite(path, {
            "DATABASE_URL": Path(rest[0]).read_text(encoding="utf-8").strip(),
            "SUPABASE_DATABASE_URL": values["DATABASE_URL"],
        })
    elif action == "to-supabase":
        if not values.get("SUPABASE_DATABASE_URL"):
            sys.exit(f"{env_file} has no SUPABASE_DATABASE_URL to go back to")

        rewrite(path, {"DATABASE_URL": values["SUPABASE_DATABASE_URL"], "SUPABASE_DATABASE_URL": None})
    elif action == "set":
        rewrite(path, dict(pair.split("=", 1) for pair in rest))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    # to-supabase takes nothing more, to-cloudsql one file, set any number
    extra = len(sys.argv) - 3
    if not {"to-supabase": extra == 0, "to-cloudsql": extra == 1, "set": extra > 0}.get("".join(sys.argv[1:2])):
        sys.exit(__doc__)

    main(*sys.argv[1:])
