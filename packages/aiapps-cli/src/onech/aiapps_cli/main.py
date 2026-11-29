"""Thin CLI entrypoint for `onech aiapps` (lazy imports to stay < 100 ms on --help)."""

from __future__ import annotations

import sys


def entry_point(argv: list[str] | None = None) -> None:
    """Invoke the `onech` CLI without eagerly importing heavy runtime dependencies."""
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in {"-h", "--help"}:
        sys.stdout.write("Usage: onech aiapps [COMMAND]\n\n1CloudHub AI apps SDK CLI.\n")
        return
    if args[0] == "--version":
        from onech.aiapps_cli import __version__

        sys.stdout.write(f"onech-aiapps-cli {__version__}\n")
        return

    import typer

    app = typer.Typer(
        name="onech",
        help="1CloudHub AI apps SDK CLI.",
        no_args_is_help=True,
    )
    aiapps_app = typer.Typer(
        name="aiapps",
        help="Stage 0-4 SDK workflow commands.",
        no_args_is_help=True,
    )
    app.add_typer(aiapps_app, name="aiapps")
    app(args=args)
