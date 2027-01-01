"""
Single-line console progress indicator for plain mode.

Writes directly to sys.stdout using carriage return (\\r) and ANSI erase-in-line
(\\033[K), bypassing the file logger so intermediate progress frames do not
pollute the log file. The line is written only when stdout is a terminal: a
piped or redirected `plain` stream stays free of control sequences
(cli_output_standards.md, 03.03). Call clear_progress() before the final
summary and from the SIGINT / SIGTERM handler; print the summary via
console_message().

Usage:
    import logging
    import signal

    from src.localization import t
    from src.logger import console_message
    from src.progress import clear_progress, update_progress

    signal.signal(signal.SIGINT, lambda signum, frame: (clear_progress(), sys.exit(130)))
    total = 5047
    for i in range(1, total + 1):
        pct = i / total * 100
        update_progress(
            t("msg.process_progress", pct=f"{pct:5.1f}", current=i, total=total)
        )

    clear_progress()
    console_message(logging.INFO, t("msg.process_done", total=total))
"""

import sys

__all__ = ["clear_progress", "update_progress"]


def _interactive() -> bool:
    """True when stdout is a terminal; otherwise nothing is written."""
    return bool(sys.stdout.isatty())


def update_progress(line: str) -> None:
    """Overwrite the current console line with updated progress text."""
    if not _interactive():
        return
    sys.stdout.write(f"\r{line}")
    sys.stdout.flush()


def clear_progress() -> None:
    """Clear the current console progress line after completion or on a signal."""
    if not _interactive():
        return
    sys.stdout.write("\r\033[K")
    sys.stdout.flush()
