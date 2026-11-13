"""Optional Chromium test of query-identity through the real question pipeline.
Requires installed backend dependencies, Playwright and Chromium. Run in a
disposable test checkout. All retrieval/model boundaries are fixtures.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import threading
import time
import types

import pytest

BACKEND = Path(__file__).resolve().parents[1] / 'newsnerd' / 'customnerd-backend'
sys.path.insert(0, str(BACKEND))

@pytest.fixture(scope='module')
def deny_external_network():
    with pytest.MonkeyPatch.context() as patch:
        for method in ('connect', 'connect_ex'):
            original = getattr(socket.socket, method)
            def guarded(sock, address, original=original):
                if isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1', 'localhost'):
                    raise RuntimeError('External sockets forbidden in fixture UI test')
                return original(sock, address)
            patch.setattr(socket.socket, method, guarded)
        yield

@pytest.fixture(scope='module')
def browser_app(tmp_path_factory, deny_external_network, request):
    sync_playwright = pytest.importorskip('playwright.sync_api').sync_playwright
    chrome = os.environ.get('CHROME_PATH') or shutil.which('google-chrome') or shutil.which('chromium')
    if not chrome: pytest.skip('Chromium executable required')
    import uvicorn
    from starlette.staticfiles import StaticFiles
    root = tmp_path_factory.mktemp('news-url-ui')
    original_cwd = Path.cwd()
    saved_env = dict(os.environ)
    os.chdir(root)
    os.environ.update(NEWSNERD_ENV_FILE=str(root / 'empty.env'), OPENAI_API_KEY='fixture-not-a-key',
                      NEWSNERD_AGENTIC='1', LLM='OpenAI', QA_LOG_ENABLED='0')
    def restore_process():
        os.chdir(original_cwd)
        os.environ.clear(); os.environ.update(saved_env)
    request.addfinalizer(restore_process)
    import main
    import extra_sources
    from sse_starlette.sse import AppStatus
    AppStatus.should_exit = False
    AppStatus.should_exit_event = None
    with pytest.MonkeyPatch.context() as patch:
        job_dir = root / 'job_state'
        job_dir.mkdir()
        patch.setattr(main, 'JOB_DIR', str(job_dir))
        fixture = {'pair': []}
        patch.setattr(main, 'determine_question_validity', lambda q: 'True')
        patch.setattr(main, 'query_generation', lambda q: ('', '', [q]))
        patch.setattr(main, 'collect_articles', lambda *a, **k: ([], {}))
        patch.setattr(main, 'collect_google_news_articles', lambda *a, **k: ([], {}))
        patch.setattr(main, 'concurrent_organize_database_articles', lambda articles, *a: [dict(x, content_access='full_text', abstract=x['summary'], journal=x['source']) for x in articles])
        patch.setattr(main, 'process_articles_by_url', lambda articles: articles)
        patch.setattr(main, 'concurrent_relevance_classification', lambda articles, q: (articles, []))
        patch.setattr(main, 'generate_final_response', lambda articles, q: 'Fixture climate policy answer [1] [2].')
        patch.setattr(main, 'print_referenced_articles', lambda answer, articles: articles)
        patch.setattr(main, 'select_featured_article_image', lambda *a, **k: {})
        patch.setattr(extra_sources, 'bbc_feed', lambda *a, **k: [])
        patch.setattr(extra_sources, 'guardian_feed', lambda *a, **k: [])
        patch.setattr(extra_sources, 'aljazeera', lambda *a, **k: [dict(fixture['pair'][0])])
        patch.setattr(extra_sources, 'npr', lambda *a, **k: [dict(fixture['pair'][1])])
        patch.setattr(extra_sources, 'wikipedia_search', lambda *a, **k: [])
        patch.setitem(sys.modules, 'search_providers', types.SimpleNamespace(search_all=lambda *a, **k: ([], {})))
        frontend = BACKEND.parent / 'customnerd-website'
        main.app.mount('/browser-ui', StaticFiles(directory=frontend, html=True))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        server = uvicorn.Server(uvicorn.Config(main.app, host='127.0.0.1', port=port, log_level='warning'))
        thread = threading.Thread(target=server.run, daemon=True); thread.start()
        until = time.time() + 20
        while not server.started and time.time() < until: time.sleep(.02)
        assert server.started
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=chrome, args=['--no-sandbox'])
            yield base, fixture, browser
            browser.close()
        server.should_exit = True; thread.join(10)
    os.chdir(original_cwd)
    os.environ.clear(); os.environ.update(saved_env)

@pytest.mark.parametrize('article_id', range(10))
def test_normal_question_keeps_query_identified_sources(browser_app, article_id):
    base, fixture, browser = browser_app
    urls = [f'https://publisher.test/article?id={article_id}', f'https://publisher.test/article?id={article_id+10}']
    fixture['pair'] = [dict(url=urls[i], title=f'Climate policy developments {label}',
                            source=f'Fixture outlet {i}', summary=f'Climate policy developments report {label}', published='')
                       for i, label in enumerate(('alpha', 'beta'))]
    page = browser.new_page(viewport={'width':1440,'height':1000}, reduced_motion='reduce')
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    page.add_init_script('window.NEWSNERD_API_URL=' + json.dumps(base))
    page.on('console', lambda message: print('BROWSER', message.type, message.text))
    page.on('pageerror', lambda error: print('PAGEERROR', error))
    page.goto(base + '/browser-ui/index.html')
    page.locator('#question').fill('climate policy developments')
    page.locator('#submit').click()
    page.locator('#confirm-submit').click(timeout=5000)
    try:
        page.wait_for_function('localStorage.getItem("generatedAnswer") !== null', timeout=15000)
        final = json.loads(page.evaluate('localStorage.getItem("generatedAnswer")'))
        assert final['timing_metrics']['pipeline_counts']['retrieved_count'] == 2
        assert {a['url'] for a in final['citations_obj']} == set(urls)
        page.wait_for_function('document.querySelector("#output").innerText.includes("Fixture climate")', timeout=5000)
        links = page.locator('a').evaluate_all('(items) => items.map(a => a.href)')
        assert set(urls) <= set(links)
        if os.environ.get('NEWS_BROWSER_SCREENSHOT'):
            page.screenshot(path=os.environ['NEWS_BROWSER_SCREENSHOT'], full_page=True)
    except Exception:
        print(page.locator('body').inner_text())
        page.screenshot(path=str(Path.cwd() / 'failure.png'), full_page=True)
        raise
    finally:
        page.close()
