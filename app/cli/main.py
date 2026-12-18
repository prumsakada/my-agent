"""DevAgent command-line interface."""

from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.database.repositories import (
    AuditRepository,
    MemoryRepository,
    ProjectRepository,
    TaskRepository,
)
from app.database.session import create_db_engine, create_session_factory, init_db_schema
from app.exceptions import DevAgentError
from app.logging import configure_logging
from app.memory.service import MemoryService
from app.services.project_service import ProjectService
from app.services.task_service import TaskService

app = typer.Typer(
    name="devagent",
    help="DevAgent: secure, low-cost multi-agent AI developer assistant.",
    no_args_is_help=True,
)
project_app = typer.Typer(help="Register and inspect project workspaces.")
task_app = typer.Typer(help="Run, inspect, diff, approve, and cancel tasks.")
memory_app = typer.Typer(help="Search and manage project memory.")

app.add_typer(project_app, name="project")
app.add_typer(task_app, name="task")
app.add_typer(memory_app, name="memory")

console = Console()
err_console = Console(stderr=True)


def _get_runtime(
    settings: Settings | None = None,
) -> tuple[Settings, Engine, sessionmaker[Session]]:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level, json_logs=cfg.log_json)
    engine = create_db_engine(cfg)
    session_factory = create_session_factory(engine)
    return cfg, engine, session_factory


@app.command()
def init(
    create_env: Annotated[
        bool,
        typer.Option("--create-env", help="Create .env from .env.example if missing."),
    ] = False,
) -> None:
    """Initialize local database schema and optionally create .env."""
    cfg, engine, _ = _get_runtime()
    init_db_schema(engine)
    console.print("[green]Database schema initialized.[/green]")

    if create_env:
        env_path = Path(".env")
        example_path = Path(".env.example")
        if env_path.exists():
            console.print("[yellow].env already exists; leaving it untouched.[/yellow]")
        elif example_path.exists():
            env_path.write_text(example_path.read_text(encoding="utf-8"), encoding="utf-8")
            console.print("[green]Created .env from .env.example (local-only defaults).[/green]")
        else:
            err_console.print("[red].env.example not found.[/red]")
            raise typer.Exit(code=1)

    console.print(
        f"Mode: provider={cfg.llm_provider}, allow_paid_api={cfg.allow_paid_api}, "
        f"max_budget_usd={cfg.max_api_budget_usd}"
    )


@app.command()
def doctor() -> None:
    """Check configuration, database connectivity, and security defaults."""
    cfg, engine, session_factory = _get_runtime()
    table = Table(title="DevAgent Diagnostics")
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Details")

    table.add_row("LLM Provider", "OK", f"{cfg.llm_provider} (model: {cfg.llm_model})")
    table.add_row(
        "Paid API Guard",
        "OK" if not cfg.allow_paid_api else "ENABLED",
        f"allow_paid_api={cfg.allow_paid_api}, max_api_budget_usd={cfg.max_api_budget_usd}",
    )
    table.add_row("Sandbox Mode", "OK", cfg.sandbox_mode)
    table.add_row(
        "Embeddings",
        "OK",
        f"provider={cfg.embedding_provider}, dimensions={cfg.embedding_dimensions}",
    )

    db_ok = True
    try:
        with session_factory() as session:
            session.execute(text("SELECT 1"))
        table.add_row("Database", "[green]OK[/green]", engine.dialect.name)
    except Exception as exc:
        db_ok = False
        table.add_row("Database", "[red]FAIL[/red]", str(exc))

    console.print(table)
    if not db_ok:
        raise typer.Exit(code=1)


@project_app.command("add")
def project_add(
    path: Annotated[str, typer.Argument(help="Path to the local project workspace.")],
    name: Annotated[
        str | None, typer.Option("--name", "-n", help="Optional unique project name.")
    ] = None,
    description: Annotated[
        str | None, typer.Option("--description", "-d", help="Project summary.")
    ] = None,
    test_profile: Annotated[
        str, typer.Option("--test-profile", help="Approved test profile.")
    ] = "pytest",
) -> None:
    """Register a project directory with DevAgent."""
    _, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        service = ProjectService(ProjectRepository(session))
        try:
            project = service.register_project(
                root_path=path,
                name=name,
                description=description,
                default_test_profile=test_profile,
            )
        except DevAgentError as exc:
            err_console.print(f"[red]Error ({exc.code}):[/red] {exc.message}")
            raise typer.Exit(code=1) from exc

    console.print(f"[green]Registered project[/green] {project.name} ({project.id})")
    console.print(f"Root path: {project.root_path}")


@project_app.command("list")
def project_list() -> None:
    """List all registered projects."""
    _, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        service = ProjectService(ProjectRepository(session))
        projects = service.list_projects()

    if not projects:
        console.print("No projects registered. Run: devagent project add ./my-project")
        return

    table = Table(title="Registered Projects")
    table.add_column("ID")
    table.add_column("Name")
    table.add_column("Test Profile")
    table.add_column("Root Path")
    for p in projects:
        table.add_row(str(p.id), p.name, p.default_test_profile, p.root_path)
    console.print(table)


@task_app.command("run")
def task_run(
    description: Annotated[str, typer.Argument(help="Software engineering task request.")],
    project_id: Annotated[
        UUID | None,
        typer.Option("--project", "-p", help="Target project UUID."),
    ] = None,
    title: Annotated[
        str | None, typer.Option("--title", "-t", help="Optional short task title.")
    ] = None,
    no_exec: Annotated[
        bool,
        typer.Option("--no-exec", help="Only create task record without running orchestrator."),
    ] = False,
) -> None:
    """Create and run a DevAgent task for a registered project."""
    cfg, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        project_repo = ProjectRepository(session)
        task_repo = TaskRepository(session)
        audit_repo = AuditRepository(session)
        memory_repo = MemoryRepository(session)
        task_service = TaskService(task_repo, project_repo, audit_repo, memory_repo)

        try:
            if project_id is None:
                projects = project_repo.list_all()
                if not projects:
                    err_console.print(
                        "[red]No registered project found. "
                        "Run `devagent project add <path>` first.[/red]"
                    )
                    raise typer.Exit(code=1)
                target_project_id = projects[0].id
            else:
                target_project_id = project_id

            task = task_service.create_task(
                project_id=target_project_id,
                description=description,
                title=title,
            )
            if not no_exec:
                task = task_service.run_task(task.id, settings=cfg)
        except DevAgentError as exc:
            err_console.print(f"[red]Error ({exc.code}):[/red] {exc.message}")
            raise typer.Exit(code=1) from exc

    console.print(f"[green]Task ID:[/green] {task.id}")
    console.print(f"Title:   {task.title}")
    console.print(f"Status:  {task.status}")
    console.print(f"Tokens:  in={task.total_input_tokens}, out={task.total_output_tokens}")
    if task.status == "WAITING_FOR_HUMAN_APPROVAL":
        console.print(
            f"\nInspect diff: [bold]devagent task diff {task.id}[/bold]\n"
            f"Approve:      [bold]devagent task approve {task.id}[/bold]"
        )


@task_app.command("status")
def task_status(task_id: Annotated[UUID, typer.Argument(help="Task UUID.")]) -> None:
    """Show concise status and token usage for a task."""
    _, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        service = TaskService(
            TaskRepository(session), ProjectRepository(session), AuditRepository(session)
        )
        try:
            task = service.get_task(task_id, include_relations=False)
        except DevAgentError as exc:
            err_console.print(f"[red]Error ({exc.code}):[/red] {exc.message}")
            raise typer.Exit(code=1) from exc

    if task.cost_unknown:
        cost_str = "unknown"
    elif task.estimated_cost_usd is not None:
        cost_str = f"${task.estimated_cost_usd:.6f}"
    else:
        cost_str = "$0.000000"

    console.print(f"Task ID: {task.id}")
    console.print(f"Status:  {task.status}")
    console.print(f"Calls:   {task.llm_calls_used}")
    console.print(f"Tokens:  in={task.total_input_tokens}, out={task.total_output_tokens}")
    console.print(f"Cost:    {cost_str}")


@task_app.command("show")
def task_show(task_id: Annotated[UUID, typer.Argument(help="Task UUID.")]) -> None:
    """Show detailed task plan, steps, approvals, and report."""
    _, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        service = TaskService(
            TaskRepository(session), ProjectRepository(session), AuditRepository(session)
        )
        try:
            task = service.get_task(task_id, include_relations=True)
        except DevAgentError as exc:
            err_console.print(f"[red]Error ({exc.code}):[/red] {exc.message}")
            raise typer.Exit(code=1) from exc

    console.print(f"[bold]Task {task.id}[/bold] — {task.title}")
    console.print(f"Status: {task.status} | Complexity: {task.complexity}")
    console.print(f"Agents: {', '.join(task.selected_agents) or 'none'}")
    if task.plan_summary:
        console.print(f"\n[bold]Plan Summary:[/bold]\n{task.plan_summary}")
    if task.steps:
        table = Table(title="Steps")
        table.add_column("#")
        table.add_column("Agent")
        table.add_column("Title")
        table.add_column("Status")
        for s in task.steps:
            table.add_row(str(s.step_order), s.agent_name, s.title, s.status)
        console.print(table)
    if task.final_report:
        console.print(f"\n[bold]Final Report:[/bold]\n{task.final_report}")
    if task.error_message:
        console.print(f"\n[red]Error/Note:[/red] {task.error_message}")


@task_app.command("cancel")
def task_cancel(task_id: Annotated[UUID, typer.Argument(help="Task UUID.")]) -> None:
    """Cancel an active task."""
    _, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        service = TaskService(
            TaskRepository(session), ProjectRepository(session), AuditRepository(session)
        )
        try:
            task = service.cancel_task(task_id)
        except DevAgentError as exc:
            err_console.print(f"[red]Error ({exc.code}):[/red] {exc.message}")
            raise typer.Exit(code=1) from exc
    console.print(f"[yellow]Cancelled task[/yellow] {task.id} (status={task.status})")


@task_app.command("diff")
def task_diff(task_id: Annotated[UUID, typer.Argument(help="Task UUID.")]) -> None:
    """Display the Git diff proposed for a task."""
    _, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        service = TaskService(
            TaskRepository(session), ProjectRepository(session), AuditRepository(session)
        )
        try:
            diff_text = service.get_task_diff(task_id)
        except DevAgentError as exc:
            err_console.print(f"[red]Error ({exc.code}):[/red] {exc.message}")
            raise typer.Exit(code=1) from exc
    if not diff_text:
        console.print("No diff recorded for this task.")
        return
    console.print(diff_text)


@task_app.command("approve")
def task_approve(
    task_id: Annotated[UUID, typer.Argument(help="Task UUID.")],
    reject: Annotated[
        bool, typer.Option("--reject", help="Reject pending approval instead.")
    ] = False,
    note: Annotated[
        str | None, typer.Option("--note", help="Optional approval decision note.")
    ] = None,
) -> None:
    """Approve or reject pending consequential changes for a task."""
    _, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        service = TaskService(
            TaskRepository(session), ProjectRepository(session), AuditRepository(session)
        )
        try:
            task, approvals = service.decide_approval(
                task_id,
                approved=not reject,
                decided_by="cli_user",
                decision_note=note,
            )
        except DevAgentError as exc:
            err_console.print(f"[red]Error ({exc.code}):[/red] {exc.message}")
            raise typer.Exit(code=1) from exc

    verb = "Rejected" if reject else "Approved"
    console.print(f"[green]{verb}[/green] {len(approvals)} approval(s) for task {task.id}")
    console.print(f"Task status: {task.status}")


@memory_app.command("search")
def memory_search(
    query: Annotated[str, typer.Argument(help="Search query.")],
    project_id: Annotated[
        UUID | None, typer.Option("--project", "-p", help="Target project UUID.")
    ] = None,
    limit: Annotated[int, typer.Option("--limit", "-k", min=1, max=20)] = 5,
) -> None:
    """Search project memories using semantic or keyword retrieval."""
    cfg, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        project_repo = ProjectRepository(session)
        memory_service = MemoryService(MemoryRepository(session), cfg)
        if project_id is None:
            projects = project_repo.list_all()
            if not projects:
                err_console.print("[red]No registered project found.[/red]")
                raise typer.Exit(code=1)
            target_project_id = projects[0].id
        else:
            target_project_id = project_id

        results = memory_service.search(target_project_id, query, limit=limit)

    if not results:
        console.print("No matching memories found.")
        return

    for item in results:
        console.print(f"[bold]{item.title}[/bold] ({item.memory_type}, {item.id})")
        console.print(item.content[:400])
        console.print("")


@memory_app.command("clear")
def memory_clear(
    project_id: Annotated[UUID, typer.Argument(help="Project UUID whose memories to delete.")],
    yes: Annotated[bool, typer.Option("--yes", help="Confirm deletion.")] = False,
) -> None:
    """Explicitly delete all stored memories for a project."""
    if not yes:
        err_console.print("[yellow]Pass --yes to confirm deleting project memory.[/yellow]")
        raise typer.Exit(code=1)
    cfg, engine, session_factory = _get_runtime()
    init_db_schema(engine)
    with session_factory() as session:
        memory_service = MemoryService(MemoryRepository(session), cfg)
        deleted = memory_service.clear_project_memory(project_id)
    console.print(f"[green]Deleted {deleted} memory record(s).[/green]")


if __name__ == "__main__":
    app()
