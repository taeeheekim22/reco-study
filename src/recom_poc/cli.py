"""CLI entrypoints (plan §4 step 9): train, serve, evaluate."""
from __future__ import annotations

import typer

from recom_poc.common.config import settings
from recom_poc.dsl import load_pipeline_config, load_schema_config
from recom_poc.serving.grpc_server import serve as run_grpc_server
from recom_poc.stores.dsl_cache import DslConfigStore
from recom_poc.stores.dsl_registry import LAYER_PIPELINE, LAYER_SCHEMA, DslConfigRegistry
from recom_poc.stores.feature_store import FeatureStore
from recom_poc.training.data import generate_synthetic_dataset
from recom_poc.training.pipeline import run_full_training_pipeline
from recom_poc.training.train import run_training
from recom_poc.training.validate import evaluate_baseline, evaluate_ranker

app = typer.Typer(help="recom-poc: multi-stage recommendation server PoC CLI")


@app.command()
def train(seed: int = 42) -> None:
    """Run dataset prep -> train -> validate -> package -> register, once."""
    entry = run_full_training_pipeline(seed=seed)
    typer.echo(f"registered {entry.model_name} v{entry.version} stage={entry.stage} metrics={entry.metrics}")


@app.command()
def serve(host: str = "0.0.0.0", port: int = 50051) -> None:
    """Run the gRPC serving app."""
    run_grpc_server(host=host, port=port)


def _dsl_store() -> DslConfigStore:
    registry = DslConfigRegistry(settings.dsl_registry_sqlite_path)
    return DslConfigStore(version_registry=registry)


@app.command(name="reload-config")
def reload_config() -> None:
    """Read config/pipeline.yaml + config/schemas.yaml fresh from disk and publish them to
    Redis -- updates the shared cache, notifies any running `serve` process to hot-reload both
    DSL layers without a restart (SERVE doc §6 hot reload / cache invalidation), and records a
    new version of each in the DSL version registry (see `list-config-versions`/`rollback-config`)."""
    store = _dsl_store()
    store.publish_pipeline_config(load_pipeline_config())
    store.publish_schema_config(load_schema_config())
    typer.echo("published pipeline DSL (Layer 2) and schema DSL (Layer 1) to Redis + version registry")


@app.command(name="list-config-versions")
def list_config_versions(layer: str = typer.Argument(..., help="pipeline or schema")) -> None:
    """List all recorded versions of a DSL layer, newest first; the active one is marked."""
    layer_key = {"pipeline": LAYER_PIPELINE, "schema": LAYER_SCHEMA}.get(layer)
    if layer_key is None:
        typer.echo(f"unknown layer {layer!r} -- expected 'pipeline' or 'schema'")
        raise typer.Exit(code=1)
    registry = DslConfigRegistry(settings.dsl_registry_sqlite_path)
    for entry in registry.list_versions(layer_key):
        marker = " (active)" if entry.is_active else ""
        typer.echo(f"v{entry.version}{marker} -- {entry.created_at}")


@app.command(name="rollback-config")
def rollback_config(
    layer: str = typer.Argument(..., help="pipeline or schema"),
    version: int = typer.Argument(..., help="version number to roll back to"),
) -> None:
    """Reactivate a prior version of a DSL layer and republish it live (hot reload), without
    deleting or altering any version history."""
    store = _dsl_store()
    if layer == "pipeline":
        store.rollback_pipeline_config(version)
    elif layer == "schema":
        store.rollback_schema_config(version)
    else:
        typer.echo(f"unknown layer {layer!r} -- expected 'pipeline' or 'schema'")
        raise typer.Exit(code=1)
    typer.echo(f"rolled back {layer} DSL to version {version} and republished it live")


@app.command()
def evaluate(seed: int = 42) -> None:
    """Train against an in-memory store and print candidate vs baseline metrics only."""
    feature_store = FeatureStore(in_memory=True)
    dataset = generate_synthetic_dataset(seed=seed)
    run = run_training(feature_store, dataset, seed=seed)
    typer.echo(f"ranker:   {evaluate_ranker(run)}")
    typer.echo(f"baseline: {evaluate_baseline(run)}")


if __name__ == "__main__":
    app()
