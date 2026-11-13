import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "newsnerd" / "customnerd-backend"))

import pytest
from extra_sources import dedupe


@pytest.mark.parametrize('left,right', [
    ('https://news.test/article?id=1', 'https://news.test/article?id=2'),
    ('https://news.test/article?story=alpha', 'https://news.test/article?story=beta'),
    ('https://news.test/article?lang=en', 'https://news.test/article?lang=fr'),
    ('https://news.test/Article', 'https://news.test/article'),
    ('https://news.test/?q=NYU', 'https://news.test/?q=nyu'),
    ('https://news.test/a?x=1&y=2', 'https://news.test/a?x=1&y=3'),
    ('https://news.test/a?tag=a&tag=b', 'https://news.test/a?tag=a'),
    ('https://news.test/a?x=', 'https://news.test/a'),
    ('https://news.test/a?x=%2F', 'https://news.test/a?x=/'),
    ('https://news.test/one', 'https://news.test/two'),
])
def test_distinct_article_urls_are_not_collapsed(left, right):
    items = [{'url': left, 'title': 'Same headline'}, {'url': right, 'title': 'Same headline'}]
    assert dedupe(items) == items


@pytest.mark.parametrize('left,right', [
    ('https://news.test/a', 'https://news.test/a'),
    ('https://NEWS.test/a', 'https://news.test/a'),
    ('https://news.test/a#top', 'https://news.test/a#bottom'),
    ('https://news.test/a?id=1#top', 'https://news.test/a?id=1'),
])
def test_duplicate_article_keeps_first_record(left, right):
    first = {'url': left, 'title': 'First'}
    assert dedupe([first, {'url': right, 'title': 'Second'}]) == [first]


def test_title_fallback_stays_case_insensitive():
    assert dedupe([{'title': 'A headline'}, {'title': 'a headline'}]) == [{'title': 'A headline'}]


def test_distinct_articles_do_not_mutate_inputs():
    items = [{'url': 'https://news.test/a?id=1'}, {'url': 'https://news.test/a?id=2'}]
    before = [dict(i) for i in items]
    dedupe(items)
    assert items == before


@pytest.mark.parametrize('article_id', list(range(10)))
def test_fetch_all_keeps_distinct_ids_with_fake_sources(monkeypatch, article_id):
    import sys
    import types
    import extra_sources as sources
    first = {'title': 'Same story title', 'url': f'https://news.test/item?id={article_id}'}
    second = {'title': 'Same story title', 'url': f'https://news.test/item?id={article_id+10}'}
    monkeypatch.setattr(sources, 'aljazeera', lambda: [dict(first)])
    monkeypatch.setattr(sources, 'npr', lambda: [dict(second)])
    monkeypatch.setattr(sources, 'wikipedia_search', lambda query: [])
    monkeypatch.setitem(sys.modules, 'search_providers', types.SimpleNamespace(search_all=lambda *a, **k: ([], {})))
    result, errors = sources.fetch_all('offline fixture', feeds=[])
    assert errors == {}
    assert {row['url'] for row in result} == {first['url'], second['url']}
