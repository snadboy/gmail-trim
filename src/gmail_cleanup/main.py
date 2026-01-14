"""CLI entry point for gmail-auto-cleanup."""

import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from gmail_cleanup import __version__
from gmail_cleanup.auth import get_credentials, run_oauth_flow, verify_credentials
from gmail_cleanup.cleanup_service import CleanupService
from gmail_cleanup.config import Settings, load_config
from gmail_cleanup.contacts_client import ContactsClient
from gmail_cleanup.exceptions import GmailCleanupError
from gmail_cleanup.gmail_client import GmailClient
from gmail_cleanup.logging_config import configure_logging

app = typer.Typer(
    name="gmail-cleanup",
    help="Automatically clean up Gmail emails based on age and preservation criteria.",
    no_args_is_help=True,
)

console = Console()


def version_callback(value: bool):
    """Show version and exit."""
    if value:
        console.print(f"gmail-auto-cleanup v{__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show version and exit.",
        callback=version_callback,
        is_eager=True,
    ),
):
    """Gmail Auto-Cleanup - Clean up old emails automatically."""
    pass


@app.command()
def run(
    dry_run: Optional[bool] = typer.Option(
        None,
        "--dry-run/--no-dry-run",
        help="Log what would be deleted without actually deleting.",
    ),
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to YAML configuration file.",
    ),
    days: Optional[int] = typer.Option(
        None,
        "--days",
        "-d",
        help="Minimum days to keep emails (overrides config days_threshold).",
        min=1,
        max=365,
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable verbose (DEBUG) logging.",
    ),
    credentials: Optional[Path] = typer.Option(
        None,
        "--credentials",
        help="Path to OAuth credentials JSON file.",
    ),
    token: Optional[Path] = typer.Option(
        None,
        "--token",
        help="Path to OAuth token file.",
    ),
):
    """Run the email cleanup process."""
    try:
        # Load configuration
        settings = load_config(config)

        # Override with CLI options
        if dry_run is not None:
            settings.dry_run = dry_run
        if days is not None:
            settings.days_threshold = days
        if verbose:
            settings.log_level = "DEBUG"
        if credentials:
            settings.credentials_path = credentials
        if token:
            settings.token_path = token

        # Configure logging
        configure_logging(
            level=settings.log_level,
            log_format=settings.log_format,
            log_file=settings.log_file,
        )

        # Get credentials (non-interactive)
        creds = get_credentials(
            settings.credentials_path,
            settings.token_path,
            interactive=False,
        )

        # Create clients
        gmail_client = GmailClient(creds)
        contacts_client = ContactsClient(creds)

        # Run cleanup
        service = CleanupService(gmail_client, contacts_client, settings)
        stats = service.run()

        # Print summary
        _print_summary(stats)

        if stats.threads_errored > 0:
            raise typer.Exit(1)

    except GmailCleanupError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]Unexpected error:[/red] {e}")
        raise typer.Exit(1)


@app.command()
def auth(
    credentials: Path = typer.Option(
        Path("credentials.json"),
        "--credentials",
        "-c",
        help="Path to OAuth client credentials JSON file.",
    ),
    token_output: Path = typer.Option(
        Path("token.json"),
        "--token-output",
        "-o",
        help="Path to save the OAuth token.",
    ),
):
    """Authenticate with Google APIs.

    This command opens a browser for the OAuth consent flow and saves
    the resulting token for future use.
    """
    try:
        console.print(f"Using credentials from: {credentials}")
        console.print(f"Token will be saved to: {token_output}")
        console.print()
        console.print("[yellow]Opening browser for authentication...[/yellow]")

        creds = run_oauth_flow(credentials, token_output)

        # Verify and show user info
        user_info = verify_credentials(creds)
        console.print()
        console.print("[green]Authentication successful![/green]")
        console.print(f"Authenticated as: {user_info.get('email')}")
        console.print(f"Token saved to: {token_output}")

    except GmailCleanupError as e:
        console.print(f"[red]Authentication failed:[/red] {e}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]Unexpected error:[/red] {e}")
        raise typer.Exit(1)


@app.command("config")
def show_config(
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to YAML configuration file.",
    ),
    validate: bool = typer.Option(
        False,
        "--validate",
        help="Validate configuration and show any errors.",
    ),
):
    """Show the effective configuration."""
    try:
        settings = load_config(config)

        table = Table(title="Configuration")
        table.add_column("Setting", style="cyan")
        table.add_column("Value", style="green")

        table.add_row("Credentials Path", str(settings.credentials_path))
        table.add_row("Token Path", str(settings.token_path))
        table.add_row("Days Threshold", str(settings.days_threshold))
        table.add_row("Keep Label", settings.keep_label)
        table.add_row("Keeper Groups", ", ".join(settings.keeper_groups))
        table.add_row("Batch Size", str(settings.batch_size))
        table.add_row("Max Threads", str(settings.max_threads))
        table.add_row("Dry Run", str(settings.dry_run))
        table.add_row("Permanent Delete", str(settings.permanent_delete))
        table.add_row("Log Level", settings.log_level)
        table.add_row("Log Format", settings.log_format)
        table.add_row("Log File", str(settings.log_file) if settings.log_file else "-")
        table.add_row("Webhook URL", settings.webhook_url or "-")

        console.print(table)

        if validate:
            console.print()
            console.print("[green]Configuration is valid.[/green]")

    except Exception as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        raise typer.Exit(1)


@app.command()
def labels(
    credentials: Optional[Path] = typer.Option(
        None,
        "--credentials",
        help="Path to OAuth credentials JSON file.",
    ),
    token: Optional[Path] = typer.Option(
        None,
        "--token",
        help="Path to OAuth token file.",
    ),
):
    """List all Gmail labels."""
    try:
        settings = Settings()
        if credentials:
            settings.credentials_path = credentials
        if token:
            settings.token_path = token

        creds = get_credentials(
            settings.credentials_path,
            settings.token_path,
            interactive=False,
        )

        client = GmailClient(creds)
        label_map = client.get_labels()

        table = Table(title="Gmail Labels")
        table.add_column("Label Name", style="cyan")
        table.add_column("Label ID", style="dim")

        for name, label_id in sorted(label_map.items()):
            table.add_row(name, label_id)

        console.print(table)

    except GmailCleanupError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)


@app.command()
def groups(
    credentials: Optional[Path] = typer.Option(
        None,
        "--credentials",
        help="Path to OAuth credentials JSON file.",
    ),
    token: Optional[Path] = typer.Option(
        None,
        "--token",
        help="Path to OAuth token file.",
    ),
):
    """List all Google contact groups."""
    try:
        settings = Settings()
        if credentials:
            settings.credentials_path = credentials
        if token:
            settings.token_path = token

        creds = get_credentials(
            settings.credentials_path,
            settings.token_path,
            interactive=False,
        )

        client = ContactsClient(creds)
        contact_groups = client.list_contact_groups()

        table = Table(title="Contact Groups")
        table.add_column("Group Name", style="cyan")
        table.add_column("Resource Name", style="dim")

        for group in sorted(contact_groups, key=lambda g: g.name):
            table.add_row(group.name, group.resource_name)

        console.print(table)

    except GmailCleanupError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)


def _print_summary(stats):
    """Print a summary table of the cleanup run."""
    table = Table(title="Cleanup Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")

    if stats.dry_run:
        table.add_row("Mode", "[yellow]DRY RUN[/yellow]")
    else:
        table.add_row("Mode", "Live")

    if stats.duration_seconds:
        table.add_row("Duration", f"{stats.duration_seconds:.1f}s")

    table.add_row("Threads Scanned", str(stats.threads_scanned))
    if stats.threads_skipped_too_new > 0:
        table.add_row("Skipped (Too New)", f"[yellow]{stats.threads_skipped_too_new}[/yellow]")
    table.add_row("Threads Deleted", str(stats.threads_deleted))
    table.add_row("Preserved (KEEP Label)", str(stats.threads_preserved_by_label))
    table.add_row("Preserved (KEEP_nnn)", str(stats.threads_preserved_by_label_days))
    table.add_row("Preserved (Contact)", str(stats.threads_preserved_by_contact))
    table.add_row("Errors", str(stats.threads_errored))

    console.print()
    console.print(table)

    # Print contact location breakdown if there are preserved contacts
    if stats.threads_preserved_by_contact > 0:
        loc_table = Table(title="Contact Location Breakdown")
        loc_table.add_column("Location", style="cyan")
        loc_table.add_column("Count", style="green")

        loc_stats = stats.contact_location_stats
        loc_table.add_row("From", str(loc_stats.from_count))
        loc_table.add_row("To", str(loc_stats.to_count))
        loc_table.add_row("CC", str(loc_stats.cc_count))
        loc_table.add_row("BCC", str(loc_stats.bcc_count))

        console.print()
        console.print(loc_table)


if __name__ == "__main__":
    app()
