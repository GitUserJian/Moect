"""Render the README posters and website screenshots with fictional data and local Edge."""
import base64
import functools
import http.server
import json
import random
import sys
import tempfile
import threading
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.annual_stats import build_report
from core.service import Service
from core.themes import archive_viewer_template, palette


def viewer(raw):
    # Each view is a different tile of one shared illustration. No separate images to maintain.
    views = ''.join(f'<view id="tile-{i}" viewBox="{i%3} {i//3} 1 1"/>' for i in range(9))
    image = base64.b64encode((ROOT/'docs/tools/weekend.webp').read_bytes()).decode('ascii')
    # Offline viewers escape '#' in resource paths, so avatars need standalone views.
    for name, box in [('weekend', '0 0 3 3'), ('friend', '2 1 1 1'), ('me', '0 1 1 1')]:
        (raw/f'{name}.svg').write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="418" height="418" viewBox="{box}">'
            f'{views}<image href="data:image/webp;base64,{image}" width="3" height="3"/></svg>', encoding='utf8')
    (raw/'dusk.webp').write_bytes((ROOT/'docs/tools/dusk.webp').read_bytes())
    messages = []
    def message(me, text, kind='text', extra=None, resources=None):
        i = len(messages)
        messages.append(dict(server_id=str(i+1), create_time=1793521800+i*60,
            time_str=f'2026-11-01 16:{30+i:02}:00', sender='我' if me else '林间', is_sender=me,
            avatar='me.svg' if me else 'friend.svg', kind=kind, text=text, extra=extra or {}, resources=resources or []))
    message(False, '还记得上次看日落的那间木屋吗？')
    message(True, '记得呀，在山顶上。')
    message(False, '', kind='image', resources=[dict(path='dusk.webp', kind='image', status='available', name='山间日落')])
    message(False, '我把那天的晚霞画下来了！')
    message(True, '下周再去一次吧，这回我带上相机。')
    message(False, '好呀，周六下午见。')
    manifest = dict(name='林间', count=len(messages), exported_at='2026-11-01',
                    chunks=[dict(file='sample.js', count=len(messages))])
    (raw/'sample.js').write_text('window.__wxChunk='+json.dumps(messages, ensure_ascii=False)+';', encoding='utf8')
    template = archive_viewer_template(ROOT/'ui', 'viewer.html', dict(mode='light', accent='violet'))
    (raw/'viewer.html').write_text(template.replace('__MANIFEST__', json.dumps(manifest, ensure_ascii=False)), encoding='utf8')


def report(sessions):
    rng = random.Random(11)
    start = int(datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=8))).timestamp())
    def messages():
        for day in range(355):
            if rng.random() < .72:
                continue
            for i in range(rng.randint(5, (36,25,42,54,30,52,38,47,58,42,68,55)[day//31])):
                yield dict(create_time=start+86400*day+36000+420*i, kind='text', is_sender=bool(i%2), text='周末去海边走走吧')
    return build_report(2026, ((s, messages()) for s in sessions), 'personal')


def fixtures():
    with tempfile.TemporaryDirectory(prefix='moect-artwork-') as tmp, ExitStack() as stack:
        svc = Service(ROOT/'ui', Path(tmp))
        stack.callback(svc.shutdown)
        svc.demo()
        state = svc.settings(dict(annual_enabled=True, theme='light', accent='violet'))
        sessions = svc.sessions()
    portraits = ['/docs/images/raw/weekend.svg#tile-'+str(i) for i in range(9)]
    sessions.extend([
        dict(display='周五放映室', is_group=True, summary='周五晚上七点半，老地方见。'),
        dict(display='小满', is_group=False),
        dict(display='咖啡与散步', is_group=True, summary='街角有一家新的手冲咖啡店。'),
    ])
    for i, s in enumerate(sessions):
        s.update(avatar_url=portraits[[0, 5, 6, 7, 1, 2, 8, 4, 3, 1][i]],
                 last_time=1793521800-i*877, member_count=7+i*3,
                 username=str(103027658+3519*i)+'@chatroom' if s['is_group'] else 'friend'+str(i))
    state['library'].update(name='小舟', demo=False, live=True, profile=dict(name='小舟', wxid='zhou', avatar_url=portraits[3]))
    state['export_dir'] = '文档 / Moect / exports'
    posts = []
    for i, caption in enumerate(('从清晨到夜里，山中的九个瞬间。', '窗边的下午。')):
        photos = portraits if i == 0 else [portraits[j] for j in (3, 1, 2)]
        posts.append(dict(key=str(i), id=str(i), author='zhou', author_name='小舟', create_time=1793521800-i*86400,
                          image_count=len(photos), thumbnails=photos, text=caption))
    moments = dict(available=True, count=46, pages=3, page=1, unparsed=0, selection=dict(label='我的朋友圈'),
                   authors=[dict(uid='zhou', name='小舟')], posts=posts)
    return dict(state=state, sessions=sessions, moments=moments,
                annual_options=dict(years=[2026]), annual_report=report(sessions),
                online_status=state['online'], tutorial_status=dict(seen=True), startup_reconnect=dict(skipped=True))


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def capture(browser, base, raw):
    data = fixtures()
    errors = []
    context = browser.new_context(viewport={'width': 1280, 'height': 800}, device_scale_factor=2, locale='zh-CN')
    context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base+'/') else route.abort())
    def page():
        tab = context.new_page()
        tab.set_default_timeout(8000)
        tab.on('pageerror', lambda error: errors.append(str(error)))
        return tab

    def shot(tab, name):
        tab.mouse.move(0, 0)
        tab.evaluate('''async () => {
            document.activeElement?.blur()
            await document.fonts.ready
            await Promise.all([...document.images].filter(i=>i.src).map(image => image.decode()))
        }''')
        tab.wait_for_timeout(850)
        tab.screenshot(path=str(raw/f'{name}.png'), caret='hide', animations='disabled')
        print(name, flush=True)

    reader = page()
    reader.goto(base+'/docs/images/raw/viewer.html')
    reader.locator('#page').filter(has_text='页').wait_for()
    shot(reader, 'viewer')
    reader.close()
    for dark in (False, True):
        app = page()
        if dark:
            data['state'].update(theme='dark', appearance=palette('dark','violet'))
        app.add_init_script('''const mock = '''+json.dumps(data, ensure_ascii=False)+''';
        window.pywebview={api:{invoke:async action=>({result:structuredClone(
            action==='account_assets'?mock.moments:mock[action]??{ok:true}
        )})}};''')
        app.clock.set_fixed_time(1793522000)
        app.goto(base+'/ui-qce/index.html')
        app.locator('#nav-sessions').wait_for()
        app.locator('#startup').wait_for(state='detached')
        if dark:
            app.locator('#nav-annual').click()
            app.get_by_role('button', name='生成个人年报', exact=True).click()
            app.locator('article .big').wait_for()
            shot(app, 'annual')
        else:
            app.locator('#nav-sessions').click()
            app.get_by_text('周末出走计划', exact=True).first.wait_for()
            shot(app, 'sessions')
            app.evaluate("window.__wce.chooseItems(window.__wce.sessions.slice(0,7).map(s=>s.username))")
            app.get_by_role('dialog').get_by_text('SQLite', exact=True).wait_for()
            shot(app, 'export')
            app.keyboard.press('Escape')
            app.get_by_role('dialog').wait_for(state='hidden')
            app.set_viewport_size({'width': 1380, 'height': 906})
            app.locator('#nav-moments').click()
            app.locator('.moments-preview-grid img').first.wait_for()
            shot(app, 'moments')
            app.set_viewport_size({'width': 1280, 'height': 800})
            app.locator('#nav-plugins').click()
            app.get_by_role('region', name='语音转文字').wait_for()
            shot(app, 'plugins')
        app.close()
    context.close()
    if errors:
        raise RuntimeError(errors)


def posters(browser, base, images):
    page = browser.new_page(viewport={'width': 1800, 'height': 800}, device_scale_factor=1.25)
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base+'/') else route.abort())
    page.goto(base+'/docs/tools/showcase.html')
    page.evaluate('document.fonts.ready')
    page.evaluate('Promise.all([...document.images].map(image => image.decode()))')
    for selector, name in [('banner', 'banner'), ('reader', 'features-1'), ('album', 'features-2'), ('year', 'features-3')]:
        page.locator('#'+selector).screenshot(path=str(images/f'{name}.png'),omit_background=True)
    banner = page.locator('#banner')
    banner.evaluate("element => element.classList.add('social')")
    banner.screenshot(path=str(images/'raw/social-preview.png'),scale='css')
    page.close()


def main():
    raw = ROOT/'docs/images/raw'
    raw.mkdir(exist_ok=True)
    viewer(raw)
    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=ROOT)) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel='msedge', headless=True)
                base = 'http://127.0.0.1:'+str(server.server_port)
                capture(browser, base, raw)
                posters(browser, base, raw.parent)
                browser.close()
        finally:
            server.shutdown()


if __name__ == '__main__':
    main()
