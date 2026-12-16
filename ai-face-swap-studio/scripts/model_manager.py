#!/usr/bin/env python3

import argparse
import json
from pathlib import Path

from backend.app.model_registry import ModelRegistry, ModelRegistryError


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect and install verified model files")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("list")
    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("model_id")
    install_parser = subparsers.add_parser("install")
    install_parser.add_argument("model_id")
    offline_parser = subparsers.add_parser("install-file")
    offline_parser.add_argument("model_id")
    offline_parser.add_argument("source", type=Path)
    rollback_parser = subparsers.add_parser("rollback")
    rollback_parser.add_argument("model_id")
    args = parser.parse_args()

    try:
        registry = ModelRegistry()
        if args.command == "list":
            payload = [registry.describe(spec.id) for spec in registry.list_specs()]
        elif args.command == "verify":
            payload = registry.describe(args.model_id)
        elif args.command == "install":
            payload = {
                "spec": registry.describe(args.model_id)["spec"],
                "status": registry.install(args.model_id).__dict__,
            }
        elif args.command == "install-file":
            payload = {
                "spec": registry.describe(args.model_id)["spec"],
                "status": registry.install_from_file(args.model_id, args.source).__dict__,
            }
        else:
            payload = {
                "spec": registry.describe(args.model_id)["spec"],
                "status": registry.rollback(args.model_id).__dict__,
            }
    except ModelRegistryError as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
