import argparse
import os
import sys

from protocol.envelope import Request
from protocol.palette import Role, paint
from protocol.wire import DEFAULT_PORT, Progress
from rclient.launch import run_gui
from rclient.transport import NetworkTransport, TransportError


def _show_progress(progress: Progress) -> None:
    of = f"/{progress.total}" if progress.total else ""
    print(f"  {progress.message}: {progress.current}{of}", end="\r", flush=True)


def _smoke_test(address: str, token: str | None) -> int:
    """Connect, scan and check, to see that the server answers."""
    host, _, port = address.partition(":")
    try:
        with NetworkTransport(host, int(port or DEFAULT_PORT), token) as transport:
            for kind, payload in (("modpack.scan", {"modpack_path": ""}), ("check.run", {})):
                response = transport.send(Request(type=kind, payload=payload), _show_progress)
                print()
                if response.error is not None:
                    print(
                        f"{paint('Error:', Role.ERROR, sys.stderr)} {response.error.message}",
                        file=sys.stderr,
                    )
                    return 2
                data = response.payload
                if kind == "modpack.scan":
                    print(f"Mods: {data['mod_count']}, recipes: {data['recipe_count']}")
                else:
                    print(f"Recipe types: {len(data['types'])}")
                    print(f"Unusable tags: {len(data['unusable_tags'])}")
    except (TransportError, ValueError) as exc:
        print(f"{paint('Error:', Role.ERROR, sys.stderr)} {exc}", file=sys.stderr)
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description="Minecraft Recipe Editor - Client CLI")
    parser.add_argument("--gui", action="store_true", help="Запустить GUI режим")
    parser.add_argument("--connect", metavar="HOST:PORT", help="Проверить связь с server serve")
    parser.add_argument("--token", default=os.environ.get("WORKBENCH_TOKEN"))
    parser.add_argument("folder", nargs="?", help="Папка сервера, открыть сразу (с --gui)")
    args = parser.parse_args()

    if args.connect and not args.gui:
        return _smoke_test(args.connect, args.token)

    if args.gui:
        try:
            run_gui(args.folder, args.connect, args.token)
        except (TransportError, ValueError) as exc:
            print(f"{paint('Error:', Role.ERROR, sys.stderr)} {exc}", file=sys.stderr)
            return 2
    else:
        print("Клиентский CLI запущен. Используйте --gui для запуска интерфейса.")


if __name__ == "__main__":
    sys.exit(main())
