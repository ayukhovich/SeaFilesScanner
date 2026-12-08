"""Проверка config.yaml и генерация .env для Docker Compose."""
import argparse
from pathlib import Path

from config_loader import CONFIG_FILE, load_raw_config, render_env, write_env


def _cmd_env(args: argparse.Namespace) -> int:
    """Команда `env`: рендерит .env из выбранного config.yaml."""
    raw = load_raw_config(args.config)
    if not raw:
        print(f"Config not found or empty: {args.config or CONFIG_FILE}")
        return 1
    target = write_env(args.output, raw)
    print(f"Wrote {len(render_env(raw))} settings to {target}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    """Команда `check`: проверяет наличие обязательных секций YAML."""
    path = Path(args.config) if args.config else CONFIG_FILE
    raw = load_raw_config(path)
    if not raw:
        print(f"Config not found or empty: {path}")
        return 1
    print(f"Config: {path}")
    print("Sections: " + ", ".join(sorted(raw.keys())))
    # Проверяем только структуру: конкретные значения валидирует Settings.
    missing = [
        name
        for name in ("seafile", "telegram", "paths", "scan", "conversion",
                     "rest", "web")
        if name not in raw
    ]
    if missing:
        print("Missing sections: " + ", ".join(missing))
        return 1
    print(f"Generated env keys: {len(render_env(raw))}")
    return 0


def main() -> int:
    """Разбирает CLI и вызывает check или env."""
    parser = argparse.ArgumentParser(description=__doc__)
    # --config общий для обеих команд, поэтому указывается до подкоманды.
    parser.add_argument("--config", help="Path to config.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    env_parser = sub.add_parser("env", help="Write .env from config.yaml")
    env_parser.add_argument("--output", default=".env", help="Output env file")
    env_parser.set_defaults(func=_cmd_env)

    check_parser = sub.add_parser("check", help="Validate config.yaml structure")
    check_parser.set_defaults(func=_cmd_check)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
