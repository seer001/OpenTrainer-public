"""CLI rendering for the training-science knowledge base.

Read-only and offline: the corpus is source code, so none of this touches the
database, the network, or the athlete's data.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from rich.console import Console
from rich.table import Table

from opentrainer.analysis.planning import evidence, knowledge
from opentrainer.analysis.planning import vault as vault_export

_STRENGTH_COLOUR = {
    "strong": "green",
    "moderate": "cyan",
    "limited": "yellow",
    "emerging": "magenta",
    "none": "dim",
}


def _grade(strength: str) -> str:
    return f"[{_STRENGTH_COLOUR.get(strength, 'white')}]{strength}[/]"


def show_entry(console: Console, item: evidence.Evidence) -> None:
    console.print(f"\n[bold]{item.id}[/]  {item.year}  {_grade(item.strength)}  {item.design}")
    console.print(f"  {item.citation}")
    console.print(f"  [blue]{item.url}[/]")
    console.print(f"  [bold]Claim[/]      {item.claim}")
    console.print(f"  [bold]Population[/] {item.population}")
    console.print(f"  [bold]Caveat[/]     [yellow]{item.caveat}[/]")
    console.print(f"  [bold]Topics[/]     {', '.join(item.topics)}  ·  {', '.join(item.sports)}")
    if item.informs:
        console.print(f"  [bold]Informs[/]    {'; '.join(item.informs)}")
    else:
        console.print("  [bold]Informs[/]    [dim]held for reference — drives nothing[/]")
    if item.contradicts:
        console.print(f"  [bold]Disagrees[/]  {', '.join(item.contradicts)}")


def search(
    console: Console,
    query: str | None,
    *,
    topic: str | None = None,
    sport: str | None = None,
    strength: str | None = None,
    since: int | None = None,
    full: bool = False,
) -> None:
    try:
        hits = knowledge.search(
            query, topic=topic, sport=sport, strength=strength, since=since
        )
    except ValueError as exc:
        console.print(f"[red]x[/] {exc}")
        raise SystemExit(2) from exc
    if not hits:
        console.print("[yellow]no matching entries[/]")
        return
    if full:
        for item in hits:
            show_entry(console, item)
        return
    table = Table(title=f"{len(hits)} of {len(knowledge.corpus())} entries")
    table.add_column("id", style="bold", no_wrap=True)
    table.add_column("yr", justify="right")
    table.add_column("strength")
    table.add_column("design")
    table.add_column("topics")
    table.add_column("drives", justify="center")
    for item in hits:
        table.add_row(
            item.id,
            str(item.year),
            _grade(item.strength),
            item.design.replace("_", " "),
            ", ".join(item.topics),
            "•" if item.drives_a_parameter else "[dim]—[/]",
        )
    console.print(table)


def coverage(console: Console) -> None:
    """Thinnest topics first — the point is to show what is missing."""
    table = Table(title="Topic coverage (thinnest first)")
    table.add_column("topic", style="bold")
    table.add_column("entries", justify="right")
    table.add_column("best evidence")
    table.add_column("applied", justify="right")
    table.add_column("newest", justify="right")
    for row in knowledge.coverage():
        marker = "[yellow]thin[/]" if row.is_thin else ""
        table.add_row(
            f"{row.topic} {marker}".strip(),
            str(row.count),
            _grade(row.best_strength),
            str(row.applied),
            str(row.newest_year or "—"),
        )
    console.print(table)


def conflicts(console: Console) -> None:
    pairs = knowledge.contradictions()
    if not pairs:
        console.print("[dim]no recorded disagreements[/]")
        return
    console.print(f"[bold]{len(pairs)} recorded disagreement(s)[/] — recorded, not resolved\n")
    for first, second in pairs:
        console.print(f"[bold]{first.id}[/] ({first.year}, {first.strength})")
        console.print(f"  {first.claim}")
        console.print(f"[bold]  ⟷  {second.id}[/] ({second.year}, {second.strength})")
        console.print(f"  {second.claim}\n")


def summary(console: Console) -> None:
    stats = knowledge.summary()
    console.print(
        f"[bold]{stats.entries} entries[/] · {stats.applied} drive a parameter · "
        f"{stats.held} held for reference"
    )
    console.print(
        f"topics {stats.topics_covered}/{stats.topics_total} covered · "
        f"{len(stats.thin_topics)} thin · {stats.contradictions} disagreements · "
        f"{stats.oldest_year}-{stats.newest_year}"
    )
    console.print(
        "designs: "
        + ", ".join(f"{name.replace('_', ' ')} {count}" for name, count in stats.by_design.items()
                    if count)
    )
    console.print(
        "strength: "
        + ", ".join(f"{_grade(name)} {count}" for name, count in stats.by_strength.items())
    )
    if stats.thin_topics:
        console.print(f"\n[yellow]thin topics[/]: {', '.join(stats.thin_topics)}")
    held = knowledge.held_for_reference()
    if held:
        console.print(
            "\n[dim]held for reference (read, recorded, wired to nothing):[/]\n  "
            + ", ".join(item.id for item in held)
        )


def why(console: Console, parameter: str) -> None:
    """What a given parameter or module rests on."""
    hits = knowledge.informed_by(parameter)
    if not hits:
        console.print(
            f"[yellow]nothing registered informs {parameter!r}[/] — either the name is wrong "
            "or the parameter is unsourced"
        )
        return
    console.print(f"[bold]{parameter}[/] rests on {len(hits)} entr(ies):")
    for item in hits:
        show_entry(console, item)


def export(console: Console, root: Path, *, dry_run: bool = False) -> None:
    """Write (or preview) the generated note tree."""
    today = date.today()
    files = vault_export.render(today)
    if dry_run:
        console.print(f"[bold]{len(files)} file(s)[/] would be written under {root}:")
        for item in files[:8]:
            console.print(f"  {item.relative_path}")
        if len(files) > 8:
            console.print(f"  … and {len(files) - 8} more")
        return
    written, removed = vault_export.write(root, today)
    console.print(f"[green]ok[/] wrote {len(written)} note(s) under {root}")
    if removed:
        console.print(f"[yellow]pruned[/] {len(removed)} stale generated note(s)")
    console.print(
        "[dim]The repo remains the source of truth; these notes are regenerated "
        "and must not be hand-edited.[/]"
    )
