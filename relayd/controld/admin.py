import argparse

from relayd.common import db
from relayd.common.settings import Settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="relayd.controld.admin")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add-client", help="create or update an API client (token lives in nginx)")
    add.add_argument("name")
    add.add_argument("--permissions", default="*", help="comma separated, * for all")
    revoke = sub.add_parser("revoke-client")
    revoke.add_argument("name")
    sub.add_parser("list-clients")
    args = parser.parse_args(argv)
    conn = db.connect(Settings.load().db_path)
    if args.cmd == "add-client":
        conn.execute(
            "INSERT INTO api_clients (name, permissions) VALUES (?, ?)"
            " ON CONFLICT(name) DO UPDATE SET permissions = excluded.permissions, revoked_at = NULL",
            (args.name, args.permissions))
        print(f"client {args.name} ready")
    elif args.cmd == "revoke-client":
        cursor = conn.execute("UPDATE api_clients SET revoked_at = ? WHERE name = ? AND revoked_at IS NULL",
                              (db.now(), args.name))
        print("revoked" if cursor.rowcount else "nothing to revoke")
    else:
        for row in conn.execute("SELECT name, permissions, revoked_at, last_used_at FROM api_clients"):
            print(tuple(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
