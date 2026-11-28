import time,subprocess,sys,os

def cooperative(root,cfg,contract,go,finish,cancel,channel):
    if not go.wait(10):return
    channel.send('opened')
    while not finish.is_set() and not cancel.is_set():time.sleep(.01)
    channel.send('cancelled' if cancel.is_set() else 'confirmed')

def orphan(root,cfg,contract,go,finish,cancel,channel):
    if not go.wait(10):return
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'])
    channel.send('opened')
    # Parent dies, browser-like descendant remains in our Job.
    os._exit(7)

def hung(root,cfg,contract,go,finish,cancel,channel):
    if not go.wait(10):return
    channel.send('opened')
    while True:time.sleep(.1)


def routed_browser(root,cfg,contract,go,finish,cancel,channel):
    from contextlib import contextmanager
    import json
    from pathlib import Path
    import re
    from max_logistics_collector import max_browser, desktop_login

    @contextmanager
    def fixture_session(profile, url):
        failure_path = Path(root) / 'login-browser-failure.json'
        primary = None

        def record_failure(stage, error):
            nonlocal primary
            if primary is not None:
                return
            name = type(error).__name__
            known = {'Error', 'TimeoutError', 'TargetClosedError', 'FileNotFoundError',
                     'PermissionError', 'OSError', 'ModuleNotFoundError'}
            network_code = re.search(r'\bnet::(ERR_[A-Z0-9_]+)\b', str(error))
            primary = {
                'stage': stage,
                'exception': name if name in known else 'Other',
                'network_code': network_code[1] if network_code else None,
                'winerror': getattr(error, 'winerror', None),
            }
            # Only synthetic stage/codes. No URL, page or raw Playwright message.
            failure_path.write_text(json.dumps(primary), encoding='ascii')

        stage = 'driver_import'
        try:
            from playwright.sync_api import sync_playwright
            stage = 'driver_start'
            with sync_playwright() as p:
                stage = 'launch'
                context = p.chromium.launch_persistent_context(str(profile), headless=False)
                try:
                    stage = 'route'
                    def respond(route):
                        if cfg.get('_fixture_abort_navigation'):
                            route.abort()
                        else:
                            route.fulfill(status=200, content_type='text/html', body=cfg['_fixture_html'])
                    context.route('**/*', respond)
                    stage = 'new_page'
                    page = context.new_page()
                    stage = 'navigation'
                    page.goto(url)
                    stage = 'worker_session'
                    yield page
                except Exception as error:
                    record_failure(stage, error)
                    raise
                finally:
                    stage = 'context_close'
                    context.close()
                stage = 'driver_stop'
        except Exception as error:
            record_failure(stage, error)
            raise
    max_browser.browser_session=fixture_session
    desktop_login._worker(root,cfg,contract,go,finish,cancel,channel)
