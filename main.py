import argparse
from pathlib import Path

import uvicorn

from app.config import Settings
from app.database import migrate, new_pool


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--migrate", action="store_true")
    mode.add_argument("--check-tunnel", action="store_true")
    mode.add_argument('--backup',type=Path,metavar='ARCHIVE')
    mode.add_argument('--restore',type=Path,metavar='ARCHIVE')
    args = parser.parse_args()
    config = Settings()
    if args.backup or args.restore:
        from app.snapshot import backup, restore
        with new_pool(config) as pool, pool.connection() as conn:
            if args.backup:
                backup(conn,config,args.backup)
            else:
                restore(conn,config,args.restore)
        print('Snapshot operation complete')
        return
    if args.check_tunnel:
        from app.tunnel import preflight

        preflight(config)
        print(
            "cloudflared OK. "
            + (
                "Configuration checked offline."
                if config.tunnel_enabled
                else "Tunnel disabled; client only checked."
            )
        )
        return
    if args.migrate:
        with new_pool(config) as pool, pool.connection() as conn:
            migrate(conn)
        print("Database migrations verified")
        return
    from app.server import create_app

    server = uvicorn.Server(
        uvicorn.Config(
            create_app(config),
            host=config.host,
            port=config.port,
            access_log=False,
            proxy_headers=False,
        )
    )
    # Claim the origin before the lifespan starts a public connector.
    with server.config.bind_socket() as sock:
        server.run(sockets=[sock])


if __name__ == "__main__":
    main()
