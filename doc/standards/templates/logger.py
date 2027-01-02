"""
Project logging module.

Dual-Channel Contract:
    - logger.debug/info/warning/error/exception write English technical records
      to the log file only, using lazy %-formatting:
          logger.debug("Query executed in %.2fs: %s", elapsed, query_name)
          logger.info("Connected to database: %s", db_host)
          logger.warning("Retrying request (attempt %d/%d)", attempt, max_retries)
          logger.error("Failed to process record %s: %s", record_id, err)
          logger.exception("Failed to process record %s", record_id)
      logger.exception() appends the traceback to the same record: the first
      line carries the prefix, the traceback lines follow; secret values are
      masked in the message and in the traceback.
    - User-facing console output defaults to English and goes through
      console_message() or the report helpers; Russian is allowed through the
      locale:
          console_message(logging.INFO, t("msg.app_started", name=APP_NAME, version=APP_VERSION))
      Russian through the locale applies to console strings only; a log record
      is English (project_standards.md, 04.06).

Output modes (mode parameter, canon - doc/standards/cli_output_standards.md):
    report - structured human report (default): header, key-value block,
             steps, and a final Result line; console_message prints a plain
             line without a timestamp
    plain  - clean stream: console_message prints
             "YYYY-MM-DD HH:MM:SS [marker] message" to stdout; use for logs
             and parsable streams
    menu   - interactive menu: the frame is rendered by src/menu.py;
             console_message is a no-op
    rich   - rich console: rendered by src/rich_console.py,
             src/console_table.py and src/console_summary.py;
             console_message is a no-op
The entry point decides the mode once at startup and resolves the
non-interactive fallback of menu and rich to plain before the first call
(cli_output_standards.md, 01.01); get_logger() stores the mode as given.

Color (report mode only):
    auto   - enabled when stdout is a TTY, TERM is not dumb, CI is empty,
             and NO_COLOR is unset
    always - forced on
    never  - forced off
    CLI_COLOR overrides the default; NO_COLOR and FORCE_COLOR are respected;
    --color in the CLI overrides both through the color parameter.

Log levels:
    file_level - file handler threshold from [logging] in config.ini (default: DEBUG)

The log file always records the full plain format (timestamp + marker + message)
in English, regardless of the console mode.

log_file_only(logger, message, level) writes an explicit record to the file
handlers only, for semantic audit events; the record obeys file_level like
any other record.

Log rotation: [logging] keep_last (disabled by default) removes older log files
for the same script when a new log file is created, so that keep_last files of
the script remain, the new one included.

Usage:
    from pathlib import Path

    from src.config import PROJECT_ROOT
    from src.logger import get_logger, report_header, report_kv, report_result

    logger = get_logger(Path(__file__).stem, log_dir=PROJECT_ROOT / "log")
    report_header("VPN profile")
    report_kv("Service", "openvpn-client@hm")
    report_result("UP")
    logger.info("Service initialized: %s", service_name)
"""

import configparser
import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import ClassVar, TextIO

__all__ = [
    "SECRET_KEYS",
    "console_message",
    "get_logger",
    "log_file_only",
    "report_error",
    "report_header",
    "report_kv",
    "report_result",
    "report_step",
]

# Secret key names whose values are masked in log output
SECRET_KEYS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "api_secret",
    "auth",
    "authorization",
    "bearer",
    "smtp_user",
    "smtp_password",
)

LEVEL_MAP: dict[str, int] = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}

MODES = ("report", "plain", "menu", "rich")
COLOR_MODES = ("auto", "always", "never")

# Width of the key column in the report block (cli_output_standards.md, 02.02).
KEY_WIDTH = 16

# Result words by class (cli_output_standards.md, 02.04): a word that fits
# several classes (UP, DOWN, OK) takes its class from the command through the
# role argument of report_result(); a two-word value is matched as a unit.
RESULT_SUCCESS = frozenset(
    {
        "UP",
        "CONNECTED",
        "CURRENT",
        "COMPLETE",
        "DEPLOYED",
        "INSTALLED",
        "BUILT",
        "ISSUED",
        "REVOKED",
        "GENERATED",
        "INITIALIZED",
        "MIGRATED",
        "APPLIED",
        "STORED",
        "KEPT",
        "REMOVED",
        "WRITTEN",
        "DONE",
        "OK",
        "ALREADY",
        "NOT RUNNING",
        "PLANNED",
    }
)
RESULT_FAILURE = frozenset({"DOWN", "FAILED"})
RESULT_ATTENTION = frozenset(
    {"SKIPPED", "CHECK", "WARNINGS", "PARTIAL", "GAPS", "DISCONNECTED", "ABSENT"}
)
# Role names of the status map (console_ui_standards.md, 03.02) and their styles.
RESULT_ROLES = {"success": "32", "attention": "33", "failure": "31", "neutral": ""}
# Every known result word; a two-word value is matched against this set as a unit.
_RESULT_WORDS = RESULT_SUCCESS | RESULT_FAILURE | RESULT_ATTENTION

_KV_PATTERN = re.compile(
    r"(?i)\b("
    + "|".join(re.escape(k) for k in SECRET_KEYS)
    + r")\b\s*[:=]\s*(?:(bearer|basic)\s+)?(?:\"[^\"]*\"|'[^']*'|\S+)"
)
_BEARER_PATTERN = re.compile(
    r"(?i)\b(bearer)\s+(?!\*\*\*)(?:\"[^\"]*\"|'[^']*'|\S+)"
)


def _replace_kv(match: re.Match[str]) -> str:
    """Replace one key-value secret match by a masked pair."""
    key = match.group(1)
    scheme = match.group(2)
    if scheme:
        return f"{key}: {scheme} ***"
    return f"{key}=***"


def _mask_secrets(text: str) -> str:
    """Mask values of known secret keys and Bearer tokens in a text."""
    masked = _KV_PATTERN.sub(_replace_kv, text)
    return _BEARER_PATTERN.sub(r"\1 ***", masked)


class _SecretFilter(logging.Filter):
    """Mask values of known secret keys and Bearer tokens in log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _mask_secrets(record.getMessage())
        record.args = None
        return True


class _MarkerFormatter(logging.Formatter):
    """Formatter using text markers [!], [i], [*] instead of level names."""

    MARKERS: ClassVar[dict[int, str]] = {
        logging.ERROR: "[!]",
        logging.CRITICAL: "[!]",
        logging.WARNING: "[*]",
        logging.INFO: "[i]",
        logging.DEBUG: "[i]",
    }

    def __init__(self, *, with_prefix: bool = True) -> None:
        super().__init__()
        self._with_prefix = with_prefix

    def format(self, record: logging.LogRecord) -> str:
        marker = self.MARKERS.get(record.levelno, "[i]")
        message = record.getMessage()
        if record.exc_info:
            # The traceback is part of the same record and is masked like the message.
            if record.exc_text is None:
                record.exc_text = _mask_secrets(self.formatException(record.exc_info))
            message = f"{message}\n{record.exc_text}"
        if self._with_prefix:
            timestamp = datetime.fromtimestamp(record.created).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            return f"{timestamp} {marker} {message}"
        return message


def _read_file_level() -> int:
    """Read file_level from [logging] in config.ini (default: DEBUG)."""
    try:
        from src.config import config
    except ImportError:
        return logging.DEBUG
    try:
        level_name = config.get(
            "logging", "file_level", fallback="DEBUG"
        ).strip().upper()
        return LEVEL_MAP.get(level_name, logging.DEBUG)
    except (configparser.NoSectionError, configparser.NoOptionError):
        return logging.DEBUG


# Console state of the process: get_logger() sets both values once at startup
# and every helper reads them, so the mode travels through no call chain.
_CONSOLE_MODE = "report"
_COLOR_MODE = "auto"


def _read_keep_last() -> int:
    """Read keep_last from [logging] in config.ini (default: 0 = disabled)."""
    try:
        from src.config import config
    except ImportError:
        return 0
    try:
        return max(0, config.getint("logging", "keep_last", fallback=0))
    except (configparser.NoSectionError, configparser.NoOptionError, ValueError):
        return 0


def _cleanup_old_logs(log_dir: Path, script_name: str, keep_last: int) -> None:
    """Remove stale log files of the script so that keep_last files remain, the new one included."""
    if keep_last <= 0:
        return
    files = sorted(
        (p for p in log_dir.glob(f"log_{script_name}_*.log") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    # The file created by this call takes one slot of keep_last.
    for stale in files[max(keep_last - 1, 0):]:
        try:
            stale.unlink()
        except OSError:
            pass


def _color_enabled(stream: TextIO = sys.stdout) -> bool:
    """Resolve color: CLI_COLOR, NO_COLOR/FORCE_COLOR, then TTY detection."""
    if _COLOR_MODE == "always":
        return True
    if _COLOR_MODE == "never":
        return False

    env_mode = os.environ.get("CLI_COLOR", "").strip().lower()
    if env_mode == "always":
        return True
    if env_mode == "never":
        return False

    if os.environ.get("NO_COLOR"):
        return False
    force = os.environ.get("FORCE_COLOR", "")
    if force and force != "0":
        return True

    if not stream.isatty():
        return False
    if os.environ.get("CI"):
        return False
    return os.environ.get("TERM", "").lower() != "dumb"


def _paint(text: str, code: str, stream: TextIO = sys.stdout) -> str:
    """Wrap text in an ANSI style when color is enabled for the stream."""
    if not _color_enabled(stream):
        return text
    return f"\033[{code}m{text}\033[0m"


def get_logger(
    script_name: str,
    log_dir: Path,
    mode: str = "report",
    color: str = "auto",
) -> logging.Logger:
    """
    Create and configure a file-only logger.

    Args:
        script_name: Script identifier used in the log file name.
        log_dir: Directory path where log files are stored.
        mode: Console output mode ("report", "plain", "menu", or "rich") as
            resolved by the entry point at startup.
        color: Color mode ("auto", "always", or "never"); the CLI --color flag
            passes its value here and overrides CLI_COLOR.

    Returns:
        Configured logging.Logger instance.
    """
    global _CONSOLE_MODE, _COLOR_MODE
    if mode not in MODES:
        mode = "report"
    if color not in COLOR_MODES:
        color = "auto"
    _CONSOLE_MODE = mode
    _COLOR_MODE = color

    log_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log_file = log_dir / f"log_{script_name}_{timestamp}.log"

    # Log rotation: [logging] keep_last (disabled by default)
    _cleanup_old_logs(log_dir, script_name, _read_keep_last())

    logger = logging.getLogger(script_name)
    logger.setLevel(logging.DEBUG)

    # Avoid adding duplicate handlers on repeated calls with the same name
    if logger.handlers:
        return logger

    # Attach secret masking filter once per logger
    logger.addFilter(_SecretFilter())

    file_level = _read_file_level()

    # File handler always uses full plain format (timestamp + marker + message)
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(file_level)
    file_handler.setFormatter(_MarkerFormatter(with_prefix=True))
    logger.addHandler(file_handler)

    return logger


def console_message(level: int, message: str) -> None:
    """
    Print an English user-facing console line (Russian opt-in through t()).

    In report mode the line goes to stdout without a timestamp; the report
    helpers build the structured block. In plain mode the line uses the strict
    "YYYY-MM-DD HH:MM:SS [marker] message" format. In menu and rich modes the
    presentation layer renders the screen, so this function is a no-op. The log
    file is never touched here.
    """
    if _CONSOLE_MODE == "report":
        print(message, flush=True)
        return
    if _CONSOLE_MODE != "plain":
        return
    marker = _MarkerFormatter.MARKERS.get(level, "[i]")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"{timestamp} {marker} {message}", flush=True)


def report_header(title: str) -> None:
    """Print the report header (bold bright yellow in an interactive TTY)."""
    if _CONSOLE_MODE != "report":
        return
    print(_paint(title, "1;93"), flush=True)


def report_kv(key: str, value: str) -> None:
    """Print one key-value pair in the key column of KEY_WIDTH characters."""
    if _CONSOLE_MODE != "report":
        return
    print(f"  {_paint(f'{key:<{KEY_WIDTH}}', '2')}{value}", flush=True)


def report_step(index: int, total: int, key: str, value: str) -> None:
    """Print one completed step as '  [n/m] key value'."""
    if _CONSOLE_MODE != "report":
        return
    width = len(str(total))
    counter = f"{index:0{width}d}" if total >= 10 else str(index)
    print(f"  [{counter}/{total}] {_paint(f'{key:<{KEY_WIDTH}}', '2')}{value}", flush=True)


def _result_code(word: str, role: str | None) -> str:
    """Style of a result word: the role of the command, else the class of the word."""
    if role is not None:
        if role not in RESULT_ROLES:
            raise ValueError(f"unknown result role: {role}")
        return RESULT_ROLES[role]
    upper = word.upper()
    if upper in RESULT_FAILURE:
        return RESULT_ROLES["failure"]
    if upper in RESULT_ATTENTION:
        return RESULT_ROLES["attention"]
    if upper in RESULT_SUCCESS:
        return RESULT_ROLES["success"]
    return RESULT_ROLES["neutral"]


def report_result(value: str, role: str | None = None, label: str = "Result") -> None:
    """
    Print the final Result line with the color of the result class.

    Args:
        value: Result word with an optional detail, for example "UP", "NOT RUNNING",
            "FAILED: port closed". A two-word result is matched as a unit.
        role: Class of the word in this command - "success", "attention", "failure"
            or "neutral" (console_ui_standards.md, 03.02). It overrides the word
            table for a word that fits several classes: DOWN after a successful
            stop is "success", DOWN of a broken channel is "failure".
        label: Label of the line; a localized report passes t("label.result").
    """
    if _CONSOLE_MODE != "report":
        return
    parts = value.split(" ", 2)
    word = parts[0]
    detail = " ".join(parts[1:])
    if len(parts) >= 2 and f"{parts[0]} {parts[1]}".upper() in _RESULT_WORDS:
        word = f"{parts[0]} {parts[1]}"
        detail = parts[2] if len(parts) == 3 else ""
    code = _result_code(word, role)
    painted = _paint(word, code) if code else word
    line = f"  {_paint(f'{label:<{KEY_WIDTH}}', '2')}{painted}"
    if detail:
        line += f" {detail}"
    print(line, flush=True)


def report_error(message: str) -> None:
    """Print 'error: <text>' to stderr; color only when stderr is a TTY."""
    if _CONSOLE_MODE != "report":
        return
    print(_paint(f"error: {message}", "31", sys.stderr), file=sys.stderr, flush=True)


def log_file_only(
    logger: logging.Logger,
    message: str,
    level: int = logging.INFO,
) -> None:
    """Write a log record to the file handlers only; the record obeys file_level."""
    record = logging.LogRecord(
        name=logger.name,
        level=level,
        pathname="",
        lineno=0,
        msg=message,
        args=None,
        exc_info=None,
    )
    for flt in logger.filters:
        if not flt.filter(record):
            return
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler) and record.levelno >= handler.level:
            handler.handle(record)
