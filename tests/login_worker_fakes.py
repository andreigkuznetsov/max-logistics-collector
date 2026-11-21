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
    from pathlib import Path
    from playwright.sync_api import sync_playwright
    from max_logistics_collector import max_browser,desktop_login
    @contextmanager
    def fixture_session(profile,url):
        with sync_playwright() as p:
            context=p.chromium.launch_persistent_context(str(profile),headless=False)
            try:
                context.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body=cfg['_fixture_html']))
                page=context.new_page();page.goto(url);yield page
            finally:context.close()
    max_browser.browser_session=fixture_session
    desktop_login._worker(root,cfg,contract,go,finish,cancel,channel)
