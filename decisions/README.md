# Architectural Decision Register (`decisions/`)

This directory records architectural and dependency decisions for `onech-aiapps`.

## Lifecycle

Every decision moves through:

`proposed` -> `taken` -> `applied` -> `superseded`

## Conventions

- Files are numbered sequentially: `NNNN-kebab-case-slug.md`.
- Every decision states **Status**, **Date**, **Owner**, **Context**, **Decision**, and **Consequences**.
- Any new or updated dependency pin must be recorded here and kept in lockstep across `pyproject.toml`, `packages/*/pyproject.toml`, `package.json`, `tools.lock`, `docs/versions.md`, and `uv.lock`.
