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

from deckbook.store import (CommentError, LocalStore, S3Store, make_store, new_comment,
                            parse_s3_url, updated_comment, validate_comments, validate_page_id)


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
