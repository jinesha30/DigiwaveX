"""Compatibility entry point for the offline line-coding benchmark."""

if __package__:
    from .eval_runner import main
else:
    from eval_runner import main

if __name__ == "__main__":
    raise SystemExit(main())
