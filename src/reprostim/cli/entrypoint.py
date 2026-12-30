# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

import logging
import os
from importlib.resources import as_file, files

import click
import yaml
from click_didyoumean import DYMGroup

from .. import _init_logger
from ..__about__ import __reprostim_name__, __version__

# setup logging
logger = logging.getLogger(__name__)


def print_version(ctx, value):
    if not value or ctx.resilient_parsing:
        return
    click.echo(__version__)
    ctx.exit()


# name of the YAML config section holding global "reprostim" options,
# all other top-level sections are treated as sub-command names
CONFIG_MAIN_SECTION: str = "reprostim"

# config file locations probed in order when -c/--config is not specified,
# the first existing one is used; relative paths are resolved against the
# current directory, "~" is expanded to the user home directory
DEFAULT_CONFIG_PATHS: tuple[str, ...] = (
    "reprostim_config.yaml",
    ".reprostim/config.yaml",
    "~/.reprostim/config.yaml",
)


def _find_default_config() -> str | None:
    for path in DEFAULT_CONFIG_PATHS:
        path = os.path.expanduser(path)
        if os.path.isfile(path):
            return path
    return None


def _validate_config_data(data: dict, path: str) -> None:
    """Validate parsed YAML config against the LinkML schema.

    :param data: Parsed top-level YAML mapping.
    :param path: Path to used config
    :raises click.BadParameter: If the config doesn't conform to the schema.
    """
    # lazy import only when config provided
    from linkml.validator import validate

    schema_res = files("reprostim") / "schemas" / "config.linkml.yaml"

    with as_file(schema_res) as schema_path:
        report = validate(data, schema=str(schema_path), target_class="ReprostimConfig")
        if report.results:
            errors = "\n".join(f"  - {r.message}" for r in report.results)
            raise click.BadParameter(
                f"invalid config '{path}':\n{errors}",
                param_hint="'-c' / '--config'",
            )


def _load_config(path: str) -> dict:
    """Load ReproStim YAML config and convert it to click ``default_map``.

    Expected layout::

        reprostim:          # global options of the main entrypoint
          log_level: DEBUG
        bids_inject:        # optional per sub-command sections
          some_option: value

    Section and option names are snake_case (``bids_inject``, ``log_level``),
    names with dashes are rejected.

    :param path: Path to the YAML config file.
    :return: Dict suitable for ``click.Context.default_map``.
    """
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise click.BadParameter(
            f"top-level YAML element must be a mapping in '{path}'",
            param_hint="'-c' / '--config'",
        )

    _validate_config_data(data, path)

    default_map: dict = {}
    for name, section in data.items():
        if section is None:
            continue
        if not isinstance(section, dict):
            raise click.BadParameter(
                f"section '{name}' must be a mapping in '{path}'",
                param_hint="'-c' / '--config'",
            )
        if name == CONFIG_MAIN_SECTION:
            default_map.update(section)
        else:
            # sections are snake_case (bids_inject), Click commands use
            # dashes (bids-inject)
            default_map[str(name).replace("_", "-")] = section
    return default_map


def _config_callback(ctx, param, value):
    # eager option: processed before the others, so populating
    # ctx.default_map here overrides click defaults of the main group
    # options and (via context inheritance) of all sub-commands
    if ctx.resilient_parsing:
        return
    if not value:
        value = _find_default_config()
        if not value:
            return
    default_map = dict(ctx.default_map or {})
    default_map.update(_load_config(value))
    ctx.default_map = default_map
    ctx.meta["reprostim.config"] = value


# group to provide commands
@click.group(cls=DYMGroup)
@click.version_option(version=__version__, prog_name=__reprostim_name__)
@click.option(
    "-c",
    "--config",
    type=click.Path(exists=True, dir_okay=False, readable=True),
    is_eager=True,
    expose_value=False,
    callback=_config_callback,
    help="Path to ReproStim YAML config file to override default option "
    "values. Global options are taken from the 'reprostim' section, "
    "sub-command options from sections named after the sub-command "
    "(e.g. 'bids_inject'). All names use underscores instead of dashes "
    "(e.g. 'log_level'). Explicit command-line options take precedence. "
    "If not specified, the first existing of "
    + ", ".join(f"'{p}'" for p in DEFAULT_CONFIG_PATHS)
    + " is used.",
)
@click.option(
    "-l",
    "--log-level",
    default="INFO",
    type=click.Choice(
        ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], case_sensitive=False
    ),
    help="Set the logging level, case-insensitive. Default is INFO.",
)
@click.option(
    "-f",
    "--log-format",
    default="%(asctime)s [%(levelname)s] %(message)s",
    help="Set the logging format string. For the pattern details see standard "
    "Python 'logging.Formatter' documentation.",
)
@click.pass_context
def main(ctx, log_level: str, log_format):
    """Command-line interface to run ReproStim tools and services.
    To see help for the specific command, run:

         reprostim COMMAND --help

    e.g. reprostim timesync-stimuli --help
    """
    # some commands require logging to stderr
    log_to_stderr: bool = ctx.invoked_subcommand in ("qr-parse",)
    _init_logger(log_level.upper(), log_format, log_to_stderr)
    logger.debug(f"{__reprostim_name__} v{__version__}")
    logger.debug(f"main(...), command={ctx.invoked_subcommand}")

    config_path = ctx.meta.get("reprostim.config")
    if config_path:
        logger.debug(f"Found and loaded config yaml: {config_path}")
        for name, section in (ctx.default_map or {}).items():
            if isinstance(section, dict) and name not in main.commands:
                logger.warning(
                    f"Unknown section '{name}' in config '{config_path}', ignored"
                )


# Import all CLI commands
from .cmd_bids_inject import bids_inject  # noqa: E402
from .cmd_bids_qr_inject import bids_qr_inject  # noqa: E402
from .cmd_bids_sidecar_inject import bids_sidecar_inject  # noqa: E402
from .cmd_detect_noscreen import detect_noscreen  # noqa: E402
from .cmd_echo import echo  # noqa: E402
from .cmd_list_displays import list_displays  # noqa: E402
from .cmd_monitor_displays import monitor_displays  # noqa: E402
from .cmd_qr_parse import qr_parse  # noqa: E402
from .cmd_setup_annex_hooks import setup_annex_hooks  # noqa: E402
from .cmd_split_video import split_video  # noqa: E402
from .cmd_timesync_stimuli import timesync_stimuli  # noqa: E402
from .cmd_video_audit import video_audit  # noqa: E402

# List all CLI commands to be included in the main group
__all_commands__ = (
    detect_noscreen,
    echo,
    list_displays,
    monitor_displays,
    qr_parse,
    timesync_stimuli,
    video_audit,
    split_video,
    bids_inject,
    bids_sidecar_inject,
    bids_qr_inject,
    setup_annex_hooks,
)

# Register all CLI commands
for cmd in __all_commands__:
    main.add_command(cmd)
