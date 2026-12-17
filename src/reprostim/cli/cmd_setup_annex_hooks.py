# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

import logging
import os
import time

import click

# setup logging
logger = logging.getLogger(__name__)


@click.command(
    help="Install git-annex hooks into a dataset repository, e.g. mark newly "
    "added videos with distribution-restrictions=sensitive-uncurated."
)
@click.option(
    "-d",
    "--dataset",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    default=".",
    show_default=True,
    help="Home directory of the dataset (git repository) to install hooks into.",
)
@click.option(
    "-s",
    "--scenarios",
    "scenarios",
    multiple=True,
    type=click.Choice(["videos-curation", "no-action"], case_sensitive=False),
    default=("videos-curation",),
    show_default=True,
    help="Scenario to install, can be repeated. 'videos-curation': mark newly "
    "added videos and _scans.tsv files with "
    "distribution-restrictions=sensitive-uncurated. 'no-action': install a "
    "no-action hook, files are NOT marked, warnings about a missing hook are "
    "silenced.",
)
@click.option(
    "-n",
    "--dry-run",
    is_flag=True,
    default=False,
    help="Print what would be installed, but do not write any files.",
)
@click.option(
    "-f",
    "--force",
    is_flag=True,
    default=False,
    help="Rewrite the scenario hook block even if it is already installed "
    "and up to date.",
)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    default=False,
    help="Enable verbose output.",
)
@click.pass_context
def setup_annex_hooks(
    ctx,
    dataset: str,
    scenarios: tuple,
    dry_run: bool,
    force: bool,
    verbose: bool,
):
    """Install git-annex hooks into a dataset repository.

    The ``videos-curation`` scenario installs a ``pre-commit-annex`` hook
    that sets ``distribution-restrictions=sensitive-uncurated`` on newly
    added annexed videos and ``_scans.tsv`` files. The ``no-action``
    scenario installs a hook that does nothing, an explicit opt-out.
    """

    from ..bids.annex_hooks import Scenario, do_main

    logger.debug("setup_annex_hooks(...)")
    logger.debug(f"Working dir    : {os.getcwd()}")
    logger.info(f"Dataset home   : {dataset}")
    logger.info(f"Scenarios      : {scenarios}")
    logger.info(f"Dry-run        : {dry_run}")
    logger.info(f"Force          : {force}")
    logger.info(f"Verbose        : {verbose}")

    start_time_sec = time.time()

    res = do_main(
        dataset_home=dataset,
        scenarios=[Scenario(s.lower()) for s in scenarios],
        dry_run=dry_run,
        force=force,
        verbose=verbose,
        out_func=click.echo,
    )

    elapsed_sec = round(time.time() - start_time_sec, 1)
    logger.debug(
        f"Command 'setup-annex-hooks' completed in {elapsed_sec} sec, exit code {res}"
    )
    if verbose:
        click.echo(
            f"Command 'setup-annex-hooks' completed in {elapsed_sec} sec, "
            f"exit code {res}"
        )
    ctx.exit(res)
