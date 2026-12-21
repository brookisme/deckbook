"""
Test Store

License: BSD 3-Clause
"""
#
# IMPORTS
#
import io
import json
from pathlib import Path
from typing import Any

import pytest

from deckbook.store import (CommentError, LocalStore, S3Store, make_store, migrate_local,
                            new_comment, parse_s3_url, updated_comment, validate_comments,
                            validate_page_id)


#
# CONSTANTS
#
PAYLOAD: dict[str, Any] = {'kind': 'comment', 'body': 'Nice $x$',
                           'anchor': {'exact': 'text', 'prefix': 'a ', 'suffix': ' b'}}


#
# PUBLIC
#
class FakeS3:
    """Just enough of a boto3 S3 client."""
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:  # noqa
        self.objects[Key] = Body

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        if Key not in self.objects:
            err = Exception('missing')
            err.response = {'Error': {'Code': 'NoSuchKey'}}  # type: ignore[attr-defined]
            raise err
        return {'Body': io.BytesIO(self.objects[Key])}

    def list_objects_v2(self, Bucket: str, Prefix: str, **_: Any) -> dict[str, Any]:  # noqa
        return {'Contents': [{'Key': k} for k in sorted(self.objects) if k.startswith(Prefix)]}

    def delete_object(self, Bucket: str, Key: str) -> None:  # noqa: N803
        self.objects.pop(Key, None)


def test_page_ids() -> None:
    assert validate_page_id('04_plot_models') == '04_plot_models'
    assert validate_page_id('paper/04_plot_models') == 'paper/04_plot_models'
    for bad in ('../x', 'a/b/c', 'paper/', '', 'a b', 'Paper/x'):
        with pytest.raises(CommentError):
            validate_page_id(bad)


def test_new_and_updated_comments() -> None:
    comment = new_comment(PAYLOAD, 'Ada')
    assert comment['author'] == 'Ada' and comment['body'] == 'Nice $x$' and comment['id']
    assert 'author' not in new_comment(PAYLOAD)
    changed = updated_comment(comment, {'body': 'new'})
    assert changed['body'] == 'new' and changed['created'] == comment['created']
    for bad in ({}, {'body': 1, 'anchor': PAYLOAD['anchor']}, {**PAYLOAD, 'kind': 'x'},
                {**PAYLOAD, 'anchor': {'exact': 'x'}}, {**PAYLOAD, 'body': 'x' * 20_001}):
        with pytest.raises(CommentError):
            new_comment(bad)
    with pytest.raises(CommentError):
        updated_comment(comment, {'text': 'x'})


def test_local_store(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    assert store.list_comments('paper/01_a') == []
    comment = new_comment(PAYLOAD)
    store.save_comment('paper/01_a', comment)
    assert (tmp_path / 'paper' / '01_a.json').is_file()
    assert store.get_comment('paper/01_a', comment['id']) == comment
    store.save_comment('paper/01_a', {**comment, 'body': 'edited'})
    assert [c['body'] for c in store.list_comments('paper/01_a')] == ['edited']
    assert store.delete_comment('paper/01_a', comment['id'])
    assert not store.delete_comment('paper/01_a', comment['id'])
    assert not (tmp_path / 'paper' / '01_a.json').exists()


def test_local_store_rejects_bad_files(tmp_path: Path) -> None:
    (tmp_path / '01_a.json').write_text('{not json')
    with pytest.raises(CommentError, match='not valid JSON'):
        LocalStore(tmp_path).list_comments('01_a')
    with pytest.raises(CommentError, match='duplicate'):
        validate_comments([new_comment(PAYLOAD) | {'id': 'x'}] * 2)


def test_s3_store() -> None:
    client = FakeS3()
    store = S3Store('bucket', '/comments/', client)
    comment = new_comment(PAYLOAD, 'Ada')
    store.save_comment('paper/01_a', comment)
    assert list(client.objects) == [f'comments/paper/01_a/{comment["id"]}.json']
    assert store.list_comments('paper/01_a') == [comment]
    assert store.get_comment('paper/01_a', 'nope') is None
    assert store.delete_comment('paper/01_a', comment['id']) and not client.objects
    client.objects['comments/01_a/bad.json'] = b'{"id": 1}'
    with pytest.raises(CommentError):
        store.get_comment('01_a', 'bad')
    assert json.loads(json.dumps(repr(store))) == 'S3Store(s3://bucket/comments)'


def test_s3_urls(tmp_path: Path) -> None:
    assert parse_s3_url('s3://my-bucket/a/b/') == ('my-bucket', 'a/b')
    assert parse_s3_url('s3://my-bucket') == ('my-bucket', '')
    with pytest.raises(ValueError):
        parse_s3_url('https://x')
    assert isinstance(make_store(tmp_path), LocalStore)
    assert isinstance(make_store(tmp_path, 's3://b-1/p', FakeS3()), S3Store)


ANCHOR: dict[str, str] = {'exact': 'x', 'prefix': '', 'suffix': ''}
EDITIONS: list[tuple[str, str]] = [('book', ''), ('slides', 'talk'), ('paper', 'paper')]


def comment_file(path: Path, text: str = 'x') -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([new_comment({'anchor': ANCHOR, 'body': text})]))
    return path


def test_pdf_page_anchors() -> None:
    comment = new_comment({'anchor': {**ANCHOR, 'page': 3}, 'body': ''})
    assert comment['anchor']['page'] == 3
    assert 'page' not in new_comment({'anchor': ANCHOR, 'body': ''})['anchor']
    for page in (0, -1, 'two', 2.5, True, 10 ** 6):
        with pytest.raises(CommentError, match='page'):
            new_comment({'anchor': {**ANCHOR, 'page': page}, 'body': ''})


def test_migrate_local(tmp_path: Path) -> None:
    comments = tmp_path / 'comments'
    comment_file(comments / '01_intro.json', 'root')
    comment_file(comments / '02_more.json', 'old')
    comment_file(comments / 'book/02_more.json', 'new')  # the target exists: leave the old one
    comment_file(comments / 'talk/01_a.json')
    comment_file(comments / 'paper/01_p.json')  # path == id: nothing to do
    messages = migrate_local(comments, EDITIONS, dry_run=True)
    assert (comments / '01_intro.json').is_file() and len(messages) == 3
    messages = migrate_local(comments, EDITIONS)
    assert messages == ['moved comments/01_intro.json -> comments/book/01_intro.json',
                        'left comments/02_more.json: comments/book/02_more.json exists',
                        'moved comments/talk/01_a.json -> comments/slides/01_a.json']
    assert json.loads((comments / 'book/01_intro.json').read_text())[0]['body'] == 'root'
    assert json.loads((comments / 'book/02_more.json').read_text())[0]['body'] == 'new'
    assert (comments / '02_more.json').is_file() and not (comments / 'talk').exists()
    assert (comments / 'paper/01_p.json').is_file()
    assert migrate_local(comments, EDITIONS) == [
        'left comments/02_more.json: comments/book/02_more.json exists']
    assert migrate_local(tmp_path / 'none', EDITIONS) == []


def test_migrate_ambiguous_path(tmp_path: Path) -> None:
    comments = tmp_path / 'comments'
    comment_file(comments / 'paper/01.json')
    assert migrate_local(comments, [('a', 'paper'), ('paper', 'p')]) == []  # paper is an id


def test_migrate_s3() -> None:
    client = FakeS3()
    store = S3Store('bucket', 'site', client)
    for key in ('site/01_intro/c1.json', 'site/talk/01_a/c2.json', 'site/paper/01_p/c3.json',
                'site/02_more/c4.json', 'site/book/02_more/c4.json', 'other/01_x/c5.json'):
        client.objects[key] = json.dumps({'id': key[-7:-5], 'anchor': ANCHOR,
                                          'body': key}).encode()
    assert len(store.migrate(EDITIONS, dry_run=True)) == 3
    messages = store.migrate(EDITIONS)
    assert messages == ['moved site/01_intro/c1.json -> site/book/01_intro/c1.json',
                        'left site/02_more/c4.json: site/book/02_more/c4.json exists',
                        'moved site/talk/01_a/c2.json -> site/slides/01_a/c2.json']
    assert sorted(client.objects) == ['other/01_x/c5.json', 'site/02_more/c4.json',
                                      'site/book/01_intro/c1.json', 'site/book/02_more/c4.json',
                                      'site/paper/01_p/c3.json', 'site/slides/01_a/c2.json']
    assert [c['body'] for c in store.list_comments('book/01_intro')] == ['site/01_intro/c1.json']
