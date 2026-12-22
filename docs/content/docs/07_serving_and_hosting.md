# Serving and hosting
<!-- result: local files, simple passwords, or a static host -->

## Locally

`deckbook serve` is a single-user server: it builds, serves, rebuilds on changes, and saves
comments, notes and settings to files in the project. It binds to `127.0.0.1`.

Pages and the API are never cached. Scripts and stylesheets are linked with `?v=<content
hash>` by the build, so browsers keep them for a year and fetch a file again only when it changes;
deckbook's bundled libraries are kept for a day; other files (figures, PDFs) are checked with the
server before each use. Moving between pages keeps the old page on screen until the next is
ready, with a short fade, in browsers with cross-document view transitions (Chrome, Edge, Safari
18+, Vivaldi).

## With passwords

Mark editions `password: true` and set two passwords, in the environment or in a git-ignored
`auth.yaml` next to the config:

```yaml
view_password: read-only-password
comment_password: commenting-password
session_secret: any-long-random-string
```

The environment variables `DECKBOOK_VIEW_PASSWORD`, `DECKBOOK_COMMENT_PASSWORD` and
`DECKBOOK_SESSION_SECRET` take precedence, and `DECKBOOK_AUTH_FILE` points at another file.

- The view password lets a reader see the protected editions without comments.
- The comment password with a name lets a reader see and write comments, signed with that name.
  Readers edit and delete only their own.
- Unprotected editions stay open, and their readers are viewers. Figures and other assets need a
  login when any edition is protected.
- Notes and settings stay in each reader's browser.
- Too many wrong passwords from one address are slowed down. Sessions are signed cookies, and
  changing a password logs everyone out.

With `--comments-s3 s3://bucket/prefix` (and `boto3` installed), comments are kept in S3, one
object per comment (`<prefix>/<edition id>/<page>/<id>.json`), for hosts without a lasting
disk.

### Comments saved by older versions

Comments are kept per edition id: `comments/<edition id>/<page>.json`, for the edition at the
site root too. Older versions of deckbook kept the root edition's comments directly in
`comments/<page>.json`, and other editions' comments under their `path`. Both get moved:

- `deckbook serve` moves local comment files at startup, and prints each move.
- `deckbook migrate-comments` does the same without serving. Add `--dry-run` to only list the
  moves.
- `deckbook migrate-comments --comments-s3 s3://bucket/prefix` moves comments kept in S3.

A file (or S3 object) whose new place is already taken stays where it is, with a warning. Merge
those by hand. Editions whose `path` is their id (`paper` in `paper/`) need no move.

Comments kept in a reader's browser move to the new key the first time the page is opened.

## On a static host

The built site works on any static host, GitHub Pages included. Comments and notes are then kept
in each reader's browser, and readers can export and import them as files.
`.github/workflows/pages.yml` in the repository builds this site and publishes it.

Every build writes an empty `.nojekyll` file at the site's root. Without it, GitHub Pages
deployed from a branch (rather than by an Actions workflow) runs Jekyll, which drops files and
folders whose names start with `_`.

## API

| Request | Does |
|---------|------|
| `GET /api/comments/<page>` | the page's comments (`<page>`: `<edition id>/<page stem>`, e.g. `paper/01_intro`) |
| `POST /api/comments/<page>` | add one from `{kind, anchor, body}` |
| `PATCH` / `DELETE /api/comments/<page>/<id>` | change its body, or delete it |
| `GET` / `PUT /api/notes[?file=x.md]` | read or save a note, with a revision check (409 on conflict) |
| `GET /api/notes/files` | the note files |
| `GET` / `PUT /api/settings` | the display settings |
| `GET /api/session` | whether logins are on, and who is logged in |
