"""Command-line interface using the shared batch engine."""
import argparse, json, sys
from dataclasses import replace
from pathlib import Path
from .batch import run_batch
from .config import load_config
from .models import BackgroundMode, Outcome, OverwritePolicy, UpscaleMode
from .scanner import discover_images, plan_jobs

def _parser():
    p = argparse.ArgumentParser(prog="artwork-restorer-cli")
    p.add_argument("--input", required=True, type=Path); p.add_argument("--output", required=True, type=Path)
    p.add_argument("--recursive", action="store_true", default=None)
    p.add_argument("--background", choices=[x.value for x in BackgroundMode])
    p.add_argument("--strict", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--upscale", choices=[x.value for x in UpscaleMode]); p.add_argument("--overwrite", choices=[x.value for x in OverwritePolicy])
    p.add_argument("--suffix"); p.add_argument("--config", type=Path)
    return p

def main(argv=None):
    try: args = _parser().parse_args(argv)
    except SystemExit as exc: return int(exc.code)
    if not args.input.is_dir() or (args.config and not args.config.is_file()):
        print("Invalid input or configuration path", file=sys.stderr); return 2
    if args.config:
        try:
            payload = json.loads(args.config.read_text(encoding="utf-8"))
            if not isinstance(payload, dict): raise ValueError("configuration root must be an object")
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            print(f"Invalid configuration: {exc}", file=sys.stderr); return 2
    settings = load_config(args.config or Path("config.json")); changes = {}
    for name in ("recursive", "strict", "suffix"):
        if getattr(args, name) is not None: changes[name] = getattr(args, name)
    if args.background: changes["background_mode"] = BackgroundMode(args.background)
    if args.upscale: changes["upscale"] = UpscaleMode(args.upscale)
    if args.overwrite: changes["overwrite"] = OverwritePolicy(args.overwrite)
    settings = replace(settings, **changes).strict_safe()
    try:
        files = discover_images(args.input, settings.recursive)
        def report(update):
            result = update.result
            detail = result.error or "; ".join(result.warnings)
            print(f"{result.outcome.value}: {update.filename}" + (f" — {detail}" if detail else ""), file=sys.stderr)
        summary = run_batch(plan_jobs(args.input, args.output, files, settings), settings, on_progress=report)
    except KeyboardInterrupt: return 130
    except (OSError, ValueError) as exc: print(str(exc), file=sys.stderr); return 2
    if summary.count(Outcome.CANCELLED): return 130
    return 1 if summary.count(Outcome.FAILED) else 0

def entrypoint(): raise SystemExit(main())
