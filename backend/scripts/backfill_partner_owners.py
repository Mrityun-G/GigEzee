"""
Write partnerOwners/<partner id> = <Firebase uid> for every partner.

The Firebase database rules (firebase/database.rules.json) let a partner
read only the booking requests and jobs under their own partner id, using
this map. The backend fills it in whenever a partner signs in; run this
once before deploying the rules, so a partner who hasn't opened the app
since still gets their requests the moment they do.

    cd backend
    .venv\\Scripts\\python scripts\\backfill_partner_owners.py            (dry run: counts only)
    .venv\\Scripts\\python scripts\\backfill_partner_owners.py --apply    (writes to Firebase)

Reads the database named by DATABASE_URL and writes with the service
account in FIREBASE_SERVICE_ACCOUNT (backend/.env). Safe to re-run: an
entry that is already right is left alone. Prints counts, never uids.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal  # noqa: E402
from app.firebase_rtdb import PARTNER_OWNERS, rtdb  # noqa: E402
from app.models.partner import Partner  # noqa: E402
from app.models.user import User  # noqa: E402


def main(apply: bool) -> int:
    with SessionLocal() as db:
        rows = (
            db.query(Partner.id, User.firebase_uid)
            .join(User, User.id == Partner.user_id)
            .all()
        )

    wanted = {
        str(partner_id): uid
        for partner_id, uid in rows
        if uid and not uid.startswith("deleted:")
    }
    current = rtdb(PARTNER_OWNERS).get() or {}

    to_write = {pid: uid for pid, uid in wanted.items() if current.get(pid) != uid}
    stale = [pid for pid in current if pid not in wanted]

    print(f"partners in the database:      {len(rows)}")
    print(f"with a usable sign-in:         {len(wanted)}")
    print(f"already linked correctly:      {len(wanted) - len(to_write)}")
    print(f"to link or correct:            {len(to_write)}")
    print(f"links for deleted partners:    {len(stale)}")

    if not apply:
        print("\nDry run: nothing written. Run with --apply to write.")
        return 0

    if to_write:
        rtdb(PARTNER_OWNERS).update(to_write)

    for pid in stale:
        rtdb(f"{PARTNER_OWNERS}/{pid}").delete()

    print(f"\nWrote {len(to_write)} link(s), removed {len(stale)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv[1:]))
