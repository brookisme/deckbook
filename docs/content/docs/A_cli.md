# Command line

```text
deckbook init [FOLDER] [--title TITLE] [--kind book|talk]
deckbook build [-c CONFIG] [-o OUT] [--force-pdf] [--require-pdf]
deckbook pdf [EDITION ...] [-c CONFIG] [--force] [--require-pdf]
deckbook pages [EDITION ...] [-c CONFIG]
deckbook ingest SOURCE --name NAME [-c CONFIG] [--layout paper|book|slides] [--force]
deckbook migrate-comments [-c CONFIG] [--comments-s3 URL] [--dry-run]
deckbook serve [-c CONFIG] [--host H] [--port P] [--tries N] [--no-rebuild] [--comments-s3 URL]
deckbook --version
```

`-c` takes the config file or its folder (default `deckbook.yaml` in the current folder).
`python -m deckbook` works the same way. Errors print one line and exit with status 1.

In the repository, `pixi run test` runs the tests, `pixi run docs` builds this site into
`docs/site`, and `pixi run serve` serves it.
