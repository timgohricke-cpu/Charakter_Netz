#!/usr/bin/env python3
"""
Oberflächen-Tests der App (Chrome headless über Playwright) mit nachgebautem Supabase-Client.

Die echten App-Dateien (index.html, app.js, style.css, sw.js, manifest, Icons) werden in einen
Temp-Ordner kopiert; statt vendor/supabase.js wird tests/ui/mock-supabase.js geladen (In-Memory-Daten,
siehe dort). Supabase selbst wird dabei NICHT angesprochen – die echten Rechte prüft tests/db/test_db.py.

Aufruf:   python3 tests/ui/test_ui.py
Voraussetzung: pip install playwright  (und: python3 -m playwright install chromium, falls kein Chrome da ist)
Ausgabe:  OK/FAIL je Prüfung, Screenshots in tests/ui/out/, Exit-Code 1 bei Fehlern.
"""
import functools, http.server, json, math, os, re, shutil, socket, sys, tempfile, threading, traceback, urllib.parse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'out')
BID = '25fe99f5-5b14-4518-94f2-9e278df9c4a9'          # eigenes Board (Ersteller test_ersteller)
BID2 = 'bbbbbbbb-0000-4000-8000-000000000002'         # fremdes Board (Besucher-Sicht)
TOK = '11111111-2222-3333-4444-555555555555'          # Freigabe-Schlüssel aus dem Nachbau
PNG = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cf00000301010018dd8db40000000049454e44ae426082')
results = []


def check(name, cond, info=''):
    results.append(bool(cond))
    print(('OK   ' if cond else 'FAIL ') + name + ('' if cond or not info else f'  -> {info}'), flush=True)


def section(name, fn, *a):
    try:
        fn(*a)
    except Exception as e:  # Abschnitt abgebrochen -> als Fehler zählen, weiter mit dem nächsten
        check(f'{name}: Abschnitt vollständig durchgelaufen', False, f'{type(e).__name__}: {str(e).splitlines()[0][:200]}')
        traceback.print_exc(limit=1)


def build_site():
    d = tempfile.mkdtemp(prefix='cn-ui-')
    for f in ['index.html', 'app.js', 'style.css', 'sw.js', 'manifest.webmanifest', 'icon.svg', 'icon-192.png', 'icon-512.png', 'apple-touch-icon.png']:
        if os.path.exists(os.path.join(ROOT, f)):
            shutil.copy(os.path.join(ROOT, f), d)
    os.makedirs(os.path.join(d, 'vendor'))
    shutil.copy(os.path.join(HERE, 'mock-supabase.js'), os.path.join(d, 'vendor', 'supabase.js'))
    # gleiche Supabase-URL wie in config.js (die App zeigt nur Bilder von dort), Schlüssel ist ein Platzhalter
    url = re.search(r"SUPABASE_URL:\s*'([^']+)'", open(os.path.join(ROOT, 'config.js')).read()).group(1)
    open(os.path.join(d, 'config.js'), 'w').write(
        f"window.CN_CONFIG = Object.freeze({{ SUPABASE_URL: '{url}', SUPABASE_KEY: 'sb_publishable_test_test_test_test', EMAIL_DOMAIN: 'users.charakter-netz.app' }});\n")
    return d, url


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def main():
    from playwright.sync_api import sync_playwright
    os.makedirs(OUT, exist_ok=True)
    site, sb_url = build_site()
    app_version = re.search(r"APP_VERSION = '([^']+)'", open(os.path.join(ROOT, 'app.js')).read()).group(1)

    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    port = free_port()
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', port), functools.partial(H, directory=site))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    U = f'http://127.0.0.1:{port}/index.html'
    errs = []

    with sync_playwright() as p:
        chrome = shutil.which('google-chrome') or shutil.which('chromium')
        b = p.chromium.launch(executable_path=chrome, args=['--no-sandbox']) if chrome else p.chromium.launch()
        MOBILE = dict(viewport={'width': 375, 'height': 812}, is_mobile=True, has_touch=True,
                      user_agent='Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36')

        def context(**kw):
            ctx = b.new_context(**({'viewport': {'width': 1200, 'height': 800}} | kw))
            ctx.route(sb_url + '/**', lambda r: r.fulfill(status=200, body=PNG, content_type='image/png'))
            try: ctx.grant_permissions(['clipboard-read', 'clipboard-write'])
            except Exception: pass
            return ctx

        def page(ctx, logged_in=True):
            pg = ctx.new_page()
            pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.add_init_script("navigator.share = async (d) => { window.__shared = d; };")
            pg.goto(U + '#/')
            pg.evaluate("localStorage.clear(); localStorage.setItem('cn-install-asked','1')" + ("" if logged_in else "; localStorage.setItem('mock-out','1')"))
            pg.reload(); pg.wait_for_timeout(700)
            return pg

        def login(pg):
            pg.evaluate("localStorage.removeItem('mock-out')"); pg.reload(); pg.wait_for_timeout(600)

        def logout(pg):
            pg.evaluate("localStorage.setItem('mock-out','1')"); pg.goto(U + '#/'); pg.reload(); pg.wait_for_timeout(600)

        # ================= 1. Grundfunktionen (Desktop) =================
        def basics():
            ctx = context(); pg = page(ctx)
            check('Startseite zeigt eigenes Board', 'Testprojekt' in pg.inner_text('body'))
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            check('Netz: 31 Kreise', pg.locator('.node').count() == 31)
            check('Netz: 30 Linien', pg.locator('.link path').count() == 30)
            n = pg.locator('.node[data-char="c1"]'); bb = n.bounding_box()
            before = pg.locator('.link-label[data-link="l1"]').get_attribute('transform')
            pg.mouse.move(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2); pg.mouse.down()
            pg.mouse.move(bb['x'] + 80, bb['y'] + 60, steps=8); pg.mouse.up(); pg.wait_for_timeout(300)
            check('Ziehen: Linienbeschriftung wandert mit', before != pg.locator('.link-label[data-link="l1"]').get_attribute('transform'))
            check('Ziehen: Position wird gespeichert', any(c[0] == 'update' and c[1] == 'characters' and c[2] and 'x' in c[2] for c in pg.evaluate('window.__calls')))
            pg.focus('.node[data-char="c2"]'); pg.keyboard.press('Enter'); pg.wait_for_timeout(200)
            check('Tastatur: Enter auf Kreis öffnet Infokarte', pg.locator('.modal h2').inner_text() == 'Charakter' and 'Figur 2' in pg.inner_text('.modal'))
            pg.keyboard.press('Escape')
            pg.focus('.link-label[data-link="l3"]'); pg.keyboard.press('Enter'); pg.wait_for_timeout(200)
            check('Tastatur: Enter auf Linie öffnet Verbindung', pg.locator('.modal h2').inner_text() == 'Verbindung')
            pg.keyboard.press('Escape')
            t0 = pg.locator('svg.net > g').get_attribute('transform')
            lg = pg.locator('.legend').bounding_box(); pg.mouse.move(lg['x'] + 5, lg['y'] + 5); pg.mouse.wheel(0, 300); pg.wait_for_timeout(100)
            check('Mausrad über Legende zoomt nicht', t0 == pg.locator('svg.net > g').get_attribute('transform'))
            pg.mouse.move(600, 500); pg.mouse.wheel(0, 300); pg.wait_for_timeout(100)
            check('Mausrad im Netz zoomt', t0 != pg.locator('svg.net > g').get_attribute('transform'))
            pg.get_by_role('button', name='＋ Charakter').click(); pg.mouse.click(300, 300); pg.wait_for_timeout(200)
            pg.fill('.modal input[placeholder="Name des Charakters"]', 'Neu<script>x</script>'); pg.get_by_role('button', name='Erstellen').click(); pg.wait_for_timeout(400)
            check('Charakter erstellen, Name nur als Text (kein HTML)', pg.locator('.node').count() == 32 and pg.locator('script:has-text("x")').count() == 0)
            pg.get_by_role('button', name='🔗 Verbinden').click()
            for cid in ['c5', 'c6']:
                bb = pg.locator(f'.node[data-char="{cid}"]').bounding_box(); pg.mouse.click(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2); pg.wait_for_timeout(150)
            pg.fill('.modal input', 'Freunde'); pg.get_by_role('button', name='Verbinden', exact=True).click(); pg.wait_for_timeout(300)
            check('Verbindung erstellen', pg.locator('.link path').count() == 31)
            pg.goto(U + f'#/b/{BID}/tabelle'); pg.wait_for_timeout(500)
            first = pg.locator('tbody tr').first.inner_text()
            pg.focus('th:has-text("Name")'); pg.keyboard.press('Enter'); pg.wait_for_timeout(200)
            check('Tabelle: Sortieren per Tastatur', pg.locator('tbody tr').first.inner_text() != first and pg.locator('th[aria-sort]').count() == 1)
            pg.fill('input[type=search]', 'verstorben'); pg.wait_for_timeout(100)
            check('Tabelle: Suche nach „verstorben“', pg.locator('tbody tr').count() == 1)
            pg.fill('input[type=search]', '')
            pg.goto(U + f'#/b/{BID}/karte'); pg.wait_for_timeout(600)
            up = pg.locator('.unplaced'); ub = up.bounding_box(); tr0 = pg.locator('.map-inner').get_attribute('style')
            pg.mouse.move(ub['x'] + 20, ub['y'] + 60); pg.mouse.wheel(0, 400); pg.wait_for_timeout(300)
            check('Karte: Liste „Noch nicht auf der Karte“ scrollt, Karte zoomt nicht', up.evaluate('e => e.scrollTop') > 0 and tr0 == pg.locator('.map-inner').get_attribute('style'))
            check('Karte: 5 Pins', pg.locator('.pin').count() == 5)
            s0 = pg.evaluate('window.__signs')
            pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))"); pg.wait_for_timeout(300)
            check('Bildadressen: keine Erneuerung, solange gültig', pg.evaluate('window.__signs') == s0)
            pg.evaluate("Date.now = ((n) => () => n() + 55*60000)(Date.now.bind(Date))")
            pg.mouse.click(5, 790)
            pg.evaluate("document.activeElement && document.activeElement.blur(); document.dispatchEvent(new Event('visibilitychange'))"); pg.wait_for_timeout(400)
            check('Bildadressen: nach ~55 min erneuert', pg.evaluate('window.__signs') == s0 + 1 and f't={s0 + 1}' in pg.locator('.map-inner > img').get_attribute('src'))
            pg.locator('.theme-btn').click()
            check('Hell/Dunkel umschaltbar', pg.evaluate('document.documentElement.dataset.theme') in ('light', 'dark'))
            pg.goto(U + '#/'); pg.wait_for_timeout(500)
            pg.locator('.user-btn').click(); pg.wait_for_timeout(200)
            pw = pg.locator('.modal input[type=password]')
            pw.nth(0).fill('altes-Passwort1'); pw.nth(1).fill('aaaaaaaa'); pw.nth(2).fill('aaaaaaaa')
            pg.get_by_role('button', name='Passwort ändern').click(); pg.wait_for_timeout(200)
            check('Konto: schwaches neues Passwort abgelehnt', 'zu leicht' in pg.inner_text('#toasts'))
            check(f'Konto: Version {app_version} angezeigt', f'Version {app_version}' in pg.inner_text('.modal'))
            pg.keyboard.press('Escape')
            pg2 = ctx.new_page(); pg2.set_content(f'<iframe src="{U}" width=600 height=400></iframe>'); pg2.wait_for_timeout(1200)
            fr = pg2.frames[1]
            check('Clickjacking: im fremden Rahmen startet die App nicht', 'eigenen Fenster' in fr.inner_text('body') and fr.locator('.topbar').count() == 0)
            ctx.close()

        # ================= 2. Japanisch =================
        def japanese():
            ctx = context(); pg = page(ctx, logged_in=False)
            pg.get_by_role('tab', name='Registrieren').click()
            pg.fill('input[name=username]', 'ｶﾀｶﾅ'); pg.fill('input[name=password]', 'Sicheres-Pw-77'); pg.fill('input[name=password2]', 'Sicheres-Pw-77')
            pg.get_by_role('button', name='Konto erstellen').click(); pg.wait_for_timeout(500)
            a = pg.evaluate('window.__auth')
            check('Japanisch: ｶﾀｶﾅ -> gleiche Adresse wie die Datenbank', a and a[-1][1] == 'u+82c79cbaee7ce41601c1a83a0dfb78dddbc6e99b@users.charakter-netz.app' and a[-1][2] == 'カタカナ', a)
            for name, expect in [('山田太郎', 'u+6b0e1c8cc616be88a16bef09ef113a91a3ecceb0@'), ('Tim_2', 'tim_2@users.charakter-netz.app')]:
                logout(pg)
                pg.fill('input[name=username]', name); pg.fill('input[name=password]', 'x'); pg.get_by_role('button', name='Anmelden', exact=True).click(); pg.wait_for_timeout(400)
                check(f'Japanisch: Anmeldung {name} -> {expect}…', pg.evaluate('window.__auth')[-1][1].startswith(expect))
            logout(pg)
            pg.fill('input[name=username]', 'ab😀'); pg.fill('input[name=password]', 'x'); pg.get_by_role('button', name='Anmelden', exact=True).click(); pg.wait_for_timeout(200)
            check('Japanisch: Emoji im Namen abgelehnt', 'japanische' in pg.inner_text('.form-error'))
            pg.goto(U + f'#/b/{BID}/netz'); login(pg); pg.wait_for_timeout(300)
            lb = pg.locator('.link-label[data-link="lj"]')
            rw = float(lb.locator('rect').get_attribute('width')); tw = lb.locator('text').evaluate('e => e.getBBox().width')
            check(f'Japanisch: Linienbeschriftung passt in den Rahmen ({tw:.0f} <= {rw:.0f})', tw <= rw)
            check('Japanisch: Name im Netz', 'カタカナ姫' in pg.locator('.node[data-char="cj1"] .node-name').text_content())
            pg.goto(U + f'#/b/{BID}/tabelle'); pg.wait_for_timeout(500)
            pg.fill('input[type=search]', 'かたかな'); pg.wait_for_timeout(100)
            check('Japanisch: Suche mit Hiragana findet Katakana', pg.locator('tbody tr').count() == 1 and 'カタカナ姫' in pg.locator('tbody tr').inner_text())
            pg.goto(U + '#/'); pg.wait_for_timeout(500); pg.get_by_role('button', name='+ Neues Board').click(); pg.wait_for_timeout(200)
            pg.fill('.modal input', 'とうきょう')
            pg.locator('.modal input').evaluate("e => e.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', isComposing:true, bubbles:true}))"); pg.wait_for_timeout(300)
            check('Japanisch: Enter während der IME-Umwandlung sendet nichts ab', pg.locator('.modal').count() == 1)
            ctx.close()

        # ================= 3. Einladung =================
        def invite():
            ctx = context(); pg = page(ctx, logged_in=False)
            pg.goto(U + f'#/s/{BID2}/{TOK}'); pg.reload(); pg.wait_for_timeout(700)
            t = pg.inner_text('body')
            check('Einladung: Seite mit 3 Schritten', 'Dir wurde ein Board geteilt' in t and 'App installieren (empfohlen)' in t and 'Board ansehen' in t)
            check('Einladung: Reiter „Registrieren“ vorausgewählt', pg.locator('.tab.active').inner_text() == 'Registrieren')
            check('Einladung: gemerkt (localStorage cn-invite)', f'#/s/{BID2}/{TOK}' in (pg.evaluate("localStorage.getItem('cn-invite')") or ''))
            pg.evaluate("(() => { const e = new Event('beforeinstallprompt'); e.prompt = () => { window.__prompted = true; }; e.userChoice = Promise.resolve({outcome:'accepted'}); window.dispatchEvent(e); })()"); pg.wait_for_timeout(200)
            check('Einladung: „App installieren“-Knopf in den Schritten, kein Extra-Dialog', pg.locator('.invite-box button:has-text("App installieren")').count() == 1 and pg.locator('.modal').count() == 0)
            pg.locator('.invite-box button:has-text("App installieren")').click(); pg.wait_for_timeout(200)
            pg.evaluate("window.dispatchEvent(new Event('appinstalled'))"); pg.wait_for_timeout(200)
            check('Einladung: nach Installation Hinweis auf neues Symbol', pg.evaluate('window.__prompted') and 'Installiert!' in pg.inner_text('.invite-box'))
            pg.goto(U + '#/'); pg.reload(); pg.wait_for_timeout(600)
            check('Einladung: nach Neustart (wie installierte App) weiter da', 'Dir wurde ein Board geteilt' in pg.inner_text('body'))
            pg.fill('input[name=username]', 'さくら'); pg.fill('input[name=password]', 'Sicheres-Pw-77'); pg.fill('input[name=password2]', 'Sicheres-Pw-77')
            pg.get_by_role('button', name='Konto erstellen').click(); pg.wait_for_timeout(1200)
            calls = pg.evaluate('window.__calls')
            check('Einladung: nach Registrierung Board angehängt', any(c[0] == 'rpc' and c[1] == 'open_shared_board' and c[2]['p_board'] == BID2 for c in calls))
            check('Einladung: Board geöffnet + „hinzugefügt“', BID2 in pg.url and 'hinzugefügt' in pg.inner_text('#toasts'))
            check('Einladung: danach gelöscht, Schlüssel nicht in der Adresse', pg.evaluate("localStorage.getItem('cn-invite')") is None and TOK not in pg.url)
            pg.evaluate(f"localStorage.setItem('cn-invite', JSON.stringify({{hash:'#/s/{BID2}/{TOK}', exp: Date.now()+60000}}))")
            pg.goto(U + '#/'); pg.reload(); pg.wait_for_timeout(1000)
            check('Einladung: bereits angemeldet -> sofort eingelöst', BID2 in pg.url)
            pg.evaluate(f"localStorage.setItem('mock-out','1'); localStorage.setItem('cn-invite', JSON.stringify({{hash:'#/s/{BID2}/{TOK}', exp: Date.now()-1}}))")
            pg.goto(U + '#/'); pg.reload(); pg.wait_for_timeout(500)
            check('Einladung: abgelaufen -> verworfen', 'geteilt' not in pg.inner_text('.auth-card') and pg.evaluate("localStorage.getItem('cn-invite')") is None)
            pg.evaluate("localStorage.setItem('cn-invite', JSON.stringify({hash:'javascript:alert(1)', exp: Date.now()+60000}))"); pg.reload(); pg.wait_for_timeout(400)
            check('Einladung: manipulierter Eintrag ignoriert', pg.evaluate("localStorage.getItem('cn-invite')") is None)
            ctx.close()

        # ================= 4. Teilen (Desktop + Handy) =================
        def sharing(mobile):
            tag = 'Handy' if mobile else 'Desktop'
            ctx = context(**MOBILE) if mobile else context(); pg = page(ctx)
            check(f'Teilen {tag}: „📤 Einladen“ nur auf eigener Board-Karte', pg.locator('.board-card:not(.shared) button:has-text("Einladen")').count() == 1)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(700)
            pg.locator('.share-btn').click(); pg.wait_for_timeout(400)
            link = pg.locator('.modal input[aria-label="Einladungslink"]').input_value()
            check(f'Teilen {tag}: Einladungsdialog mit Link', pg.locator('.modal h2').inner_text() == 'Zum Board einladen' and link.endswith(f'#/s/{BID}/{TOK}'))
            hrefs = {a.inner_text(): urllib.parse.unquote(a.get_attribute('href')) for a in pg.locator('.share-grid a').all()}
            check(f'Teilen {tag}: WhatsApp', hrefs.get('WhatsApp', '').startswith('https://api.whatsapp.com/send?text=') and link in hrefs['WhatsApp'])
            check(f'Teilen {tag}: Telegram', hrefs.get('Telegram', '').startswith('https://t.me/share/url?url=') and link in hrefs['Telegram'])
            check(f'Teilen {tag}: E-Mail', hrefs.get('E-Mail', '').startswith('mailto:?subject=') and link in hrefs['E-Mail'])
            check(f'Teilen {tag}: SMS nur auf dem Handy', ('SMS' in hrefs) == mobile)
            pg.locator('.share-box button:has-text("Teilen …")').click(); pg.wait_for_timeout(200)
            sh = pg.evaluate('window.__shared')
            check(f'Teilen {tag}: Teilen-Menü des Geräts', sh and sh['url'] == link)
            with ctx.expect_page() as newp:
                pg.locator('.share-grid button:has-text("Discord")').click()
            newp.value.close()
            check(f'Teilen {tag}: Discord kopiert Link + öffnet Discord', pg.evaluate('navigator.clipboard.readText()') == link)
            pg.screenshot(path=os.path.join(OUT, f'teilen_{tag.lower()}.png'))
            pg.keyboard.press('Escape')
            pg.goto(U + f'#/b/{BID2}/netz'); pg.wait_for_timeout(700)
            check(f'Teilen {tag}: Besucher sieht keinen Teilen-Knopf', pg.locator('.share-btn').count() == 0 and 'Nur ansehen' in pg.inner_text('.topbar'))
            pg.goto(U + '#/'); pg.wait_for_timeout(600)
            pg.locator('button[aria-label="App weiterempfehlen"]').click(); pg.wait_for_timeout(300)
            check(f'App teilen {tag}: nur App-Link, ohne Board/Schlüssel', pg.locator('.modal input').input_value() == U)
            pg.keyboard.press('Escape')
            check(f'{tag}: Kopfleiste ohne seitliches Scrollen', pg.evaluate('document.documentElement.scrollWidth') <= (375 if mobile else 1200))
            logout(pg)
            check(f'App teilen {tag}: 📣 auch auf der Anmeldeseite', pg.locator('button[aria-label="App weiterempfehlen"]').count() == 1)
            ctx.close()

        # ================= 5. Handy-Ansichten =================
        def mobile_views():
            ctx = context(**MOBILE); pg = page(ctx)
            for v in ['netz', 'tabelle', 'karte']:
                pg.goto(U + f'#/b/{BID}/{v}'); pg.wait_for_timeout(800)
                check(f'Handy: {v} ohne seitliches Scrollen', pg.evaluate('document.documentElement.scrollWidth') <= 375)
                pg.screenshot(path=os.path.join(OUT, f'handy_{v}.png'))
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(500)
            check('Handy: Hinweis ohne „Mausrad“', 'Mausrad' not in pg.inner_text('.hint'))
            pg.goto(U + f'#/b/{BID}/tabelle'); pg.wait_for_timeout(500)
            check('Handy: Suchfeld breit genug (>= 180 px)', pg.locator('input[type=search]').bounding_box()['width'] >= 180)
            pg.locator('.share-btn').click(); pg.wait_for_timeout(300)
            check('Handy: Teilen-Dialog passt', pg.evaluate('document.documentElement.scrollWidth') <= 375)
            pg.keyboard.press('Escape')
            logout(pg)
            pg.goto(U + f'#/s/{BID2}/{TOK}'); pg.reload(); pg.wait_for_timeout(800)
            check('Handy: Einladungsseite ohne seitliches Scrollen', pg.evaluate('document.documentElement.scrollWidth') <= 375)
            check('Handy: Tastatur bei Einladung nicht automatisch offen', pg.evaluate('document.activeElement.tagName') != 'INPUT')
            pg.screenshot(path=os.path.join(OUT, 'handy_einladung.png'), full_page=True)
            ctx.close()

        # ================= 6. Updates (Service Worker) =================
        def updates():
            ctx = context(); pg = page(ctx)
            pg.wait_for_timeout(1000); pg.reload(); pg.wait_for_timeout(1000)
            check('Updates: Service Worker steuert die Seite', pg.evaluate('!!navigator.serviceWorker.controller'))
            pg.evaluate("navigator.serviceWorker.dispatchEvent(new Event('controllerchange'))"); pg.wait_for_timeout(500)
            check('Updates: gleiche Version -> kein Hinweis', pg.locator('.update-banner').count() == 0)
            pg.evaluate("(() => { const f = window.fetch; window.fetch = (u, o) => String(u).endsWith('app.js') ? Promise.resolve(new Response(\"const APP_VERSION = '999';\")) : f(u, o); })()")
            pg.evaluate("navigator.serviceWorker.dispatchEvent(new Event('controllerchange'))"); pg.wait_for_timeout(500)
            check('Updates: neue Version -> Hinweis „Jetzt aktualisieren“', pg.locator('.update-banner').count() == 1)
            sw = open(os.path.join(ROOT, 'sw.js')).read()
            check('Updates: sw.js-Cache-Name enthält eine Versionsnummer', re.search(r"charakter-netz-v\d+", sw) is not None)
            ctx.close()

        # ================= 7. Verstorbene + Auswahl im Netz =================
        def selection():
            ctx = context(); pg = page(ctx)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            N = lambda cid: pg.locator(f'.node[data-char="{cid}"]')
            op = lambda cid: float(N(cid).evaluate('e => getComputedStyle(e).opacity'))
            cls = lambda cid: N(cid).get_attribute('class')
            lk = lambda lid: pg.locator(f'.link-label[data-link="{lid}"]').get_attribute('class')
            # Verstorbene: Fraktionsfarbe bleibt, Kreis verblasst/halbdurchsichtig
            check('Verstorben: behält Fraktionsfarbe (Ostlande)', N('c4').evaluate("e => e.style.getPropertyValue('--c')") == '#3498db')
            check('Verstorben: halbdurchsichtig (Deckkraft 0,5)', abs(op('c4') - 0.5) < 0.01 and op('c5') == 1)
            check('Verstorben: Legende zeigt Fraktion trotz nur verstorbener Mitglieder + Hinweis „verblasst“',
                  pg.locator('.legend button[data-faction="f2"]').count() == 1 and 'verblasst' in pg.inner_text('.legend'))
            check('Auswahl: ohne Auswahl ist nichts ausgeblendet', pg.locator('.node.dim').count() == 0 and pg.locator('.focus-clear').is_hidden())
            # Fraktion in der Legende anklicken -> nur Mitglieder
            pg.locator('.legend button[data-faction="f2"]').click(); pg.wait_for_timeout(250)
            check('Legende: Fraktion anklicken zeigt nur Mitglieder', all('dim' not in cls(c) for c in ['c4', 'c10', 'c11']) and 'dim' in cls('c0') and 'dim' in cls('c5'))
            check('Auswahl: Ausgewählte haben Leuchtring', 'picked' in cls('c10') and N('c10').locator('.halo').evaluate('e => getComputedStyle(e).display') != 'none')
            check('Auswahl: Ausgeblendete minimal sichtbar (0,08), Verstorbene moderat (0,5)', abs(op('c5') - 0.08) < 0.01 and abs(op('c4') - 0.5) < 0.01 and op('c10') == 1)
            check('Auswahl: Verbindungen ohne gewähltes Ende werden ausgeblendet', 'dim' in lk('l10') and 'dim' in lk('l5'))
            fbt = pg.locator('.focus-btn').evaluate('e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]')
            check('Auswahl-Knopf aktiv: Schrift lesbar (weiß auf Akzentfarbe)', fbt[0] == 'rgb(255, 255, 255)' and fbt[0] != fbt[1], fbt)
            check('Legende: gewählte Fraktion markiert + Knopf zeigt Anzahl', pg.locator('.legend button[data-faction="f2"]').get_attribute('aria-pressed') == 'true' and '3/31' in pg.inner_text('.focus-btn'))
            pg.locator('.legend button[data-faction="f2"]').click(); pg.wait_for_timeout(200)
            check('Legende: zweiter Klick hebt Auswahl auf', pg.locator('.node.dim').count() == 0)
            # Infokarte -> „Im Netz hervorheben“: Charakter + alle seine Verbindungen
            pg.focus('.node[data-char="c5"]'); pg.keyboard.press('Enter'); pg.wait_for_timeout(200)
            pg.locator('.modal button:has-text("Im Netz hervorheben")').click(); pg.wait_for_timeout(300)
            check('Infokarte: „Im Netz hervorheben“ zeigt Charakter + Verbundene', 'picked' in cls('c5') and 'dim' not in cls('c0') and 'picked' not in cls('c0') and 'dim' in cls('c6'))
            check('Auswahl: Verbindungen des Gewählten hervorgehoben', 'hl' in lk('l5') and 'dim' in lk('l6')
                  and pg.locator('.link:not(.dim) path').first.evaluate('e => parseFloat(getComputedStyle(e).strokeWidth)') >= 4)
            check('Auswahl: „✕ Auswahl aufheben“ sichtbar', pg.locator('.focus-clear').is_visible())
            # Auswahl-Fenster
            pg.locator('.focus-btn').click(); pg.wait_for_timeout(200)
            check('Auswahl-Fenster: öffnet mit Fraktionen, Charakteren, Status', pg.locator('.focus-panel').count() == 1 and pg.locator('.focus-panel .fchip').count() == 2
                  and pg.locator('.focus-panel .focus-row').count() == 31 and pg.locator('.focus-panel .seg [aria-checked="true"]').inner_text() == 'Beide')
            check('Auswahl-Fenster: gewählter Charakter steht oben und ist angehakt', pg.locator('.focus-row input').first.is_checked() and 'Figur 5' in pg.locator('.focus-row').first.inner_text())
            pg.locator('.focus-panel input[data-opt="cNb"]').uncheck(); pg.wait_for_timeout(150)
            check('Auswahl-Fenster: „Mit ihren Verbindungen“ aus -> nur der Charakter', 'dim' in cls('c0') and 'dim' not in cls('c5'))
            bb = N('c7').bounding_box(); pg.mouse.click(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2 - 10); pg.wait_for_timeout(200)
            check('Auswahl-Fenster offen: Klick auf Kreis wählt ihn aus (statt Infokarte)', pg.locator('.modal').count() == 0 and 'picked' in cls('c7')
                  and pg.locator('.focus-row input[data-char="c7"]').is_checked())
            pg.mouse.click(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2 - 10); pg.wait_for_timeout(200)
            check('Auswahl-Fenster offen: zweiter Klick wählt wieder ab', 'picked' not in cls('c7'))
            pg.locator('.focus-panel button:has-text("Alles zurücksetzen")').click(); pg.wait_for_timeout(150)
            pg.locator('.focus-panel .fchip[data-faction="f1"]').click(); pg.locator('.focus-panel input[data-opt="fNb"]').check(); pg.wait_for_timeout(150)
            # (Testdaten: Nordreich = c0, c1, c10 -> mit Verbindungen sind alle sichtbar, cj1 über c1)
            check('Fraktion + „Mit ihren Verbindungen“: Mitglieder und Verbundene sichtbar', 'picked' in cls('c0') and 'picked' in cls('c1') and 'dim' not in cls('c29') and 'picked' not in cls('c29') and 'dim' not in cls('cj1') and 'picked' not in cls('cj1'))
            pg.locator('.focus-panel input[data-opt="fNb"]').uncheck(); pg.wait_for_timeout(100)
            check('Fraktion ohne Verbindungen: nur Mitglieder', 'dim' in cls('c29') and 'dim' in cls('cj1') and 'dim' not in cls('c10'))
            pg.locator('.focus-panel input[data-opt="fNb"]').check(); pg.wait_for_timeout(100)
            pg.locator('.focus-panel .seg button[data-life="alive"]').click(); pg.wait_for_timeout(150)
            check('Status „Lebende“: Verstorbene ausgeblendet', 'dim' in cls('c4') and 'dim' not in cls('c3'))
            pg.locator('.focus-panel .seg button[data-life="dead"]').click(); pg.wait_for_timeout(150)
            check('Status „Verstorbene“: nur Verstorbene', 'dim' not in cls('c4') and 'dim' in cls('c3') and 'dim' in cls('c0'))
            pg.locator('.focus-panel button:has-text("Alles zurücksetzen")').click(); pg.locator('.focus-panel .seg button[data-life="dead"]').click(); pg.wait_for_timeout(150)
            check('Status allein (ohne Auswahl) wirkt auf alle', pg.locator('.node:not(.dim)').count() == 1 and 'dim' not in cls('c4'))
            pg.locator('.focus-panel button:has-text("Alles zurücksetzen")').click(); pg.wait_for_timeout(150)
            pg.fill('.focus-panel input[type=search]', 'かたかな'); pg.wait_for_timeout(150)
            check('Auswahl-Fenster: Charaktersuche (auch Hiragana -> Katakana)', pg.locator('.focus-row').count() == 1 and 'カタカナ姫' in pg.locator('.focus-row').inner_text())
            pg.fill('.focus-panel input[type=search]', '')
            t0 = pg.locator('svg.net > g').get_attribute('transform'); fb = pg.locator('.focus-list').bounding_box()
            pg.mouse.move(fb['x'] + 20, fb['y'] + 30); pg.mouse.wheel(0, 300); pg.wait_for_timeout(150)
            check('Auswahl-Fenster: Mausrad scrollt die Liste, Netz zoomt nicht', t0 == pg.locator('svg.net > g').get_attribute('transform'))
            check('Auswahl: zurückgesetzt -> alles normal sichtbar', pg.locator('.node.dim').count() == 0 and pg.locator('.link-label.dim').count() == 0 and pg.locator('.focus-clear').is_hidden())
            pg.locator('.legend button[data-faction="f1"]').click(); pg.goto(U + f'#/b/{BID}/tabelle'); pg.wait_for_timeout(400); pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(500)
            check('Auswahl bleibt beim Wechsel Tabelle -> Netz erhalten', 'picked' in cls('c0') and 'dim' in cls('c5'))
            pg.screenshot(path=os.path.join(OUT, 'auswahl_desktop.png'))
            pg.goto(U + f'#/b/{BID}/tabelle')
            pg.wait_for_timeout(400); pg.fill('input[type=search]', 'verstorben'); pg.wait_for_timeout(150)
            av = pg.locator('tbody tr .avatar').first
            check('Tabelle: Avatar verstorben halbdurchsichtig + Fraktionsfarbe', 'dead' in av.get_attribute('class') and av.evaluate("e => e.style.getPropertyValue('--c')") == '#3498db')
            pg.goto(U + f'#/b/{BID}/karte'); pg.wait_for_timeout(600)
            pin = pg.locator('.pin[data-char="c4"]')
            check('Karte: verstorbener Pin verblasst', abs(float(pin.evaluate('e => getComputedStyle(e).opacity')) - 0.55) < 0.01)
            # Lange Namen in „Noch nicht auf der Karte“ werden gekürzt (kein seitliches Scrollen)
            # (Testdaten nur im Speicher ändern: nicht neu laden, sondern über die Startseite neu öffnen)
            pg.evaluate("window.__db.characters.find(c => c.id === 'c20').name = 'Sehr langer Name ' + 'ラ'.repeat(60)")
            pg.goto(U + '#/'); pg.wait_for_timeout(400); pg.goto(U + f'#/b/{BID}/karte'); pg.wait_for_timeout(800)
            up = pg.locator('.unplaced')
            check('Karte: langer Name ist wirklich in der Liste', 'ラララ' in up.inner_text())
            check('Karte: lange Namen in der Liste gekürzt, kein seitliches Scrollen', up.evaluate('e => e.scrollWidth <= e.clientWidth + 1'))
            # Fehlerbehebung: langsames Speichern schließt keinen neu geöffneten Dialog
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(600)
            free = pg.evaluate("""() => { const r = []; for (let y = 760; y > 150 && r.length < 2; y -= 23) for (let x = 230; x < 1150 && r.length < 2; x += 37) { const e = document.elementFromPoint(x, y); if (e && e.matches('svg.net') && !r.some(p => Math.abs(p[0] - x) < 150)) r.push([x, y]); } return r; }""")
            pg.get_by_role('button', name='＋ Charakter').click(); pg.mouse.click(*free[0]); pg.wait_for_timeout(200)
            pg.fill('.modal input[placeholder="Name des Charakters"]', 'Langsam'); pg.evaluate('window.__delay = 400')
            pg.get_by_role('button', name='Erstellen').click(); pg.wait_for_timeout(50); pg.keyboard.press('Escape'); pg.wait_for_timeout(50)
            pg.mouse.click(*free[1]); pg.wait_for_timeout(100)
            pg.fill('.modal input[placeholder="Name des Charakters"]', 'Zweiter Entwurf'); pg.wait_for_timeout(1800); pg.evaluate('window.__delay = 0')
            check('Fehler behoben: langsames Speichern schließt neuen Dialog nicht', pg.locator('.modal').count() == 1
                  and pg.locator('.modal input[placeholder="Name des Charakters"]').input_value() == 'Zweiter Entwurf' and 'Langsam' in pg.locator('svg.net').text_content())
            pg.keyboard.press('Escape')
            # Besucher kann die Auswahl auch nutzen
            pg.goto(U + f'#/b/{BID2}/netz'); pg.wait_for_timeout(700)
            check('Besucher: Auswahl verfügbar', pg.locator('.focus-btn').count() == 1)
            ctx.close()
            # Handy
            ctx = context(**MOBILE); pg = page(ctx)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            pg.locator('.focus-btn').click(); pg.wait_for_timeout(300)
            pb = pg.locator('.focus-panel').bounding_box()
            check('Handy: Charakterliste im Auswahl-Fenster nicht zusammengedrückt (>= 100 px)', pg.locator('.focus-list').bounding_box()['height'] >= 100)
            check('Handy: Auswahl-Fenster passt (375 px), Hinweis ausgeblendet', pg.evaluate('document.documentElement.scrollWidth') <= 375 and pb['x'] >= 0 and pb['x'] + pb['width'] <= 375 and pg.locator('.hint').is_hidden())
            pg.screenshot(path=os.path.join(OUT, 'handy_auswahl.png'))
            ctx.close()

        # ================= 8. Übersicht: Linien, Beschriftungen, Hover, Detailstufen, Inseln, Anordnen =================
        def overview():
            ctx = context(); pg = page(ctx)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            N = lambda cid: pg.locator(f'.node[data-char="{cid}"]')
            LB = lambda lid: pg.locator(f'.link-label[data-link="{lid}"]')
            LG = lambda lid: pg.locator('.link').nth(pg.locator('.link-label').evaluate_all(f"(ls) => ls.findIndex(l => l.dataset.link === '{lid}')"))
            op = lambda loc: float(loc.evaluate('e => getComputedStyle(e).opacity'))
            pos = lambda loc: [float(v) for v in re.findall(r'-?[\d.]+', loc.get_attribute('transform'))[:2]]
            check('Linien leicht gebogen (Kurve, Bogen ≤ 36 px)', ' Q' in pg.locator('.link path').first.get_attribute('d'))
            check('Linie mit gemeinsamer Fraktion in Fraktionsfarbe', 'shared' in LG('l1').get_attribute('class') and LG('l1').evaluate("e => e.style.getPropertyValue('--c')") == '#e74c3c')
            check('Linie ohne gemeinsame Fraktion neutral', 'shared' not in LG('l2').get_attribute('class') and LG('l2').evaluate("e => e.style.getPropertyValue('--c')") == '')
            p0, p1, pl = pos(N('c0')), pos(N('c1')), pos(LB('l1'))
            check('Beschriftung rückt zum weniger verbundenen Ende', math.dist(pl, p1) < math.dist(pl, p0) - 20)
            boxes = pg.evaluate("""() => [...document.querySelectorAll('.link-label:not(.culled):not(.dim)')].map(e => { const r = e.querySelector('rect').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })""")
            ov = [(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:] if a[0] < b[2] - 1 and a[2] > b[0] + 1 and a[1] < b[3] - 1 and a[3] > b[1] + 1]
            culled = pg.locator('.link-label.culled')
            check(f'Beschriftungen überlappen nicht ({len(boxes)} sichtbar, {culled.count()} ausgeblendet)', not ov and culled.count() > 0 and op(culled.first) == 0, ov[:2])
            # Hover
            bb = N('c5').bounding_box(); pg.mouse.move(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2 - 10); pg.wait_for_timeout(200)
            check('Hover: Kreis + Verbundene hervorgehoben, Rest abgeblasst', 'hovering' in pg.locator('.canvas').get_attribute('class')
                  and 'hov' in N('c5').get_attribute('class') and 'hov' in N('c0').get_attribute('class') and abs(op(N('c6')) - 0.3) < 0.01)
            check('Hover: Beschriftung der Verbindungen sichtbar (auch wenn sonst ausgeblendet)', 'hov' in LB('l5').get_attribute('class') and op(LB('l5')) == 1)
            pg.mouse.move(5, 790); pg.wait_for_timeout(150)
            check('Hover: verlassen -> alles wieder normal', 'hovering' not in pg.locator('.canvas').get_attribute('class') and op(N('c6')) == 1)
            # Detailstufen
            check('Detailstufe nah: Namen normal groß', pg.locator('.canvas').get_attribute('data-lod') == 'near' and N('c0').locator('.node-name').evaluate('e => getComputedStyle(e).fontSize') == '13px')
            seen = set()
            for _ in range(30):
                pg.mouse.move(600, 450); pg.mouse.wheel(0, 120); pg.wait_for_timeout(30); seen.add(pg.locator('.canvas').get_attribute('data-lod'))
                if pg.locator('.canvas').get_attribute('data-lod') == 'far': break
            check('Detailstufen: beim Herauszoomen nah -> mittel -> fern', {'near', 'mid', 'far'} <= seen | {'near'} and 'mid' in seen and 'far' in seen, seen)
            nm = lambda cid: op(N(cid).locator('.node-name'))
            ranks = pg.evaluate("() => Object.fromEntries([...document.querySelectorAll('.node')].map(n => [n.dataset.char, n.dataset.rank]))")
            rc = next(k for k, v in ranks.items() if v == 'c')
            check('Detailstufe fern: keine Linienbeschriftungen, nur wichtigste Namen (größer)', op(LB('l3')) == 0 and ranks['c0'] == 'a' and nm('c0') == 1 and nm(rc) == 0
                  and float(N('c0').locator('.node-name').evaluate('e => parseFloat(getComputedStyle(e).fontSize)')) > 13)
            pg.get_by_role('button', name='Alles zeigen').click(); pg.wait_for_timeout(200)
            check('Detailstufe: „Alles zeigen“ -> wieder nah', pg.locator('.canvas').get_attribute('data-lod') == 'near')
            # Fraktionsinseln
            # (seit 2.8 gewollt geändert: Insel = Hauptfraktion, d. h. erste Fraktion; c10 hat Ostlande zuerst -> nur in der Ostlande-Insel)
            check('Inseln: jeder Charakter in der Insel seiner Hauptfraktion (c10: Ostlande, nicht Nordreich)', pg.locator('.island[data-faction="f1"] circle').count() == 2
                  and pg.locator('.island[data-faction="f2"] circle').count() == 3 and pg.locator('.island-name').count() == 2)
            pg.evaluate("window.__db.characters.find(c => c.id === 'c11').x = 4000")
            pg.goto(U + '#/'); pg.wait_for_timeout(400); pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(700)
            check('Inseln: weit entfernte Mitglieder bilden eigene Teilinsel (Verzweigung/Trennung)', pg.locator('.island-name').count() == 3 and pg.locator('.island[data-faction="f2"] line').count() == 1)
            pg.locator('.islands-btn').click(); pg.wait_for_timeout(150)
            check('Inseln: ausschaltbar (und gemerkt)', pg.locator('.island').count() == 0 and pg.evaluate("localStorage.getItem('cn-islands')") == '0')
            pg.reload(); pg.wait_for_timeout(700)
            check('Inseln: bleiben nach Neuladen aus', pg.locator('.island').count() == 0 and pg.locator('.islands-btn').get_attribute('aria-pressed') == 'false')
            pg.locator('.islands-btn').click(); pg.wait_for_timeout(150)
            check('Inseln: wieder einschaltbar', pg.locator('.island').count() == 2)
            # Anordnen + Rückgängig
            before = pg.evaluate("() => Object.fromEntries(window.__db.characters.filter(c => c.board_id === '" + BID + "').map(c => [c.id, [c.x, c.y]]))")
            n0 = len(pg.evaluate('window.__calls'))
            pg.locator('.arrange-btn').click(); pg.wait_for_timeout(200)
            check('Anordnen: fragt vorher nach (nach Fraktionsinseln)', pg.locator('.modal h2').inner_text() == 'Alle Charaktere anordnen?' and 'Fraktionsinseln' in pg.inner_text('.modal'))
            pg.locator('.modal button:has-text("Abbrechen")').click(); pg.wait_for_timeout(200)
            check('Anordnen: „Abbrechen“ ändert nichts', pg.locator('.modal').count() == 0 and not [c for c in pg.evaluate('window.__calls')[n0:] if c[0] == 'update'])
            pg.locator('.arrange-btn').click(); pg.wait_for_timeout(200)
            pg.locator('.modal button:has-text("Anordnen")').click(); pg.wait_for_timeout(1500)
            calls = [c for c in pg.evaluate('window.__calls')[n0:] if c[0] == 'update' and c[1] == 'characters']
            nodes = pg.evaluate("() => [...document.querySelectorAll('.node')].map(n => { const m = n.getAttribute('transform').match(/-?[\\d.]+/g).map(Number); return [n.dataset.char, m[0], m[1], +n.querySelector('.node-bg').getAttribute('r')]; })")
            gapmin = min(math.dist(a[1:3], b[1:3]) - a[3] - b[3] for i, a in enumerate(nodes) for b in nodes[i + 1:])
            P = {n[0]: n[1:3] for n in nodes}
            check(f'Anordnen: gespeichert ({len(calls)} Positionen), kein Kreis überlappt (Abstand ≥ {gapmin:.0f} px)', len(calls) >= 25 and gapmin >= 40)
            check('Anordnen: Fraktionsmitglieder liegen beieinander', math.dist(P['c0'], P['c1']) < math.dist(P['c0'], P['c11']) and math.dist(P['c4'], P['c11']) < math.dist(P['c4'], P['c1']))
            # (seit 2.8 gewollt geändert: c10 gehört zur Ostlande-Insel und liegt an deren Rand Richtung Nordreich)
            nord = ((P['c0'][0] + P['c1'][0]) / 2, (P['c0'][1] + P['c1'][1]) / 2)
            check('Anordnen: Charakter mit zwei Fraktionen am Rand seiner Hauptinsel, zur anderen Fraktion hin', math.dist(P['c10'], nord) < min(math.dist(P['c4'], nord), math.dist(P['c11'], nord))
                  and math.dist(P['c10'], P['c11']) < math.dist(P['c10'], nord))
            names = pg.locator('.island-name').evaluate_all('ts => ts.map(t => t.textContent)')
            check('Anordnen: genau eine Insel je Fraktion (keine Teilinseln)', sorted(names) == ['Nordreich', 'Ostlande'], names)
            check('Anordnen: „↶ Rückgängig“ erscheint', pg.locator('.undo-btn').count() == 1)
            pg.screenshot(path=os.path.join(OUT, 'angeordnet.png'))
            pg.locator('.undo-btn').click(); pg.wait_for_timeout(1500)
            after = pg.evaluate("() => Object.fromEntries(window.__db.characters.filter(c => c.board_id === '" + BID + "').map(c => [c.id, [c.x, c.y]]))")
            check('Rückgängig: alte Positionen wiederhergestellt', after == before and pg.locator('.undo-btn').count() == 0)
            big = pg.evaluate("""() => { const f = [...Array(12)].map((_, i) => ({ id: 'F' + i })); const ch = [...Array(400)].map((_, i) => ({ id: 'x' + i, name: 'N' + i, factionIds: i % 7 === 0 ? ['F' + (i % 12), 'F' + ((i + 3) % 12)] : i % 11 === 0 ? [] : ['F' + (i % 12)] }));
                const ls = [...Array(700)].map((_, i) => ({ a: 'x' + ((i * 37) % 400), b: 'x' + ((i * 91 + 5) % 400) })).filter(l => l.a !== l.b);
                const t = performance.now(); const p = window.__cnLayout(ch, ls, f); const ms = performance.now() - t;
                const deg = {}; for (const l of ls) { deg[l.a] = (deg[l.a] || 0) + 1; deg[l.b] = (deg[l.b] || 0) + 1; } const r = (id) => Math.min(52, Math.round(32 + 4.5 * Math.sqrt(deg[id] || 0)));
                let g = 1e9; const ids = [...p.keys()]; for (let i = 0; i < ids.length; i++) for (let j = i + 1; j < ids.length; j++) { const a = p.get(ids[i]), b = p.get(ids[j]); g = Math.min(g, Math.hypot(a.x - b.x, a.y - b.y) - r(ids[i]) - r(ids[j])); }
                return [p.size, ms, g]; }""")
            check(f'Anordnen groß: 400 Charaktere in {big[1]:.0f} ms, ohne Überlappung (Abstand {big[2]:.0f})', big[0] == 400 and big[1] < 3000 and big[2] >= 40)
            # Realistisches Board (Silber-Trilogie, 59 Charaktere, viele Mehrfach-Fraktionen): eine Insel je Fraktion, keine Überlappung
            silber = open(os.path.join(ROOT, 'tests', 'data', 'silber.json'), encoding='utf-8').read()
            sv = pg.evaluate("""(txt) => { const b = JSON.parse(txt); const ch = b.characters.map(c => ({ id: c.id, name: c.name, factionIds: c.factions }));
                const p = window.__cnLayout(ch, b.links, b.factions);
                const deg = {}; for (const l of b.links) { deg[l.a] = (deg[l.a] || 0) + 1; deg[l.b] = (deg[l.b] || 0) + 1; } const r = (id) => Math.min(52, Math.round(32 + 4.5 * Math.sqrt(deg[id] || 0)));
                let g = 1e9; const ids = [...p.keys()]; for (let i = 0; i < ids.length; i++) for (let j = i + 1; j < ids.length; j++) { const a = p.get(ids[i]), q = p.get(ids[j]); g = Math.min(g, Math.hypot(a.x - q.x, a.y - q.y) - r(ids[i]) - r(ids[j])); }
                const split = []; for (const f of b.factions) { const m = ch.filter(c => c.factionIds[0] === f.id).map(c => p.get(c.id)); const n = m.length; if (!n) continue;
                  const inT = Array(n).fill(false), best = Array(n).fill(Infinity); best[0] = 0; let comps = 1;
                  for (let k = 0; k < n; k++) { let u = -1; for (let i = 0; i < n; i++) if (!inT[i] && (u < 0 || best[i] < best[u])) u = i; inT[u] = true; if (k && best[u] > 430) comps++;
                    for (let v = 0; v < n; v++) if (!inT[v]) best[v] = Math.min(best[v], Math.hypot(m[u].x - m[v].x, m[u].y - m[v].y)); }
                  if (comps > 1) split.push(f.name); }
                return [p.size, g, split]; }""", silber)
            check(f'Anordnen Silber-Board: {sv[0]} Charaktere, eine Insel je Fraktion, ohne Überlappung (Abstand {sv[1]:.0f})', sv[0] == 81 and not sv[2] and sv[1] >= 40, sv[2])
            N('c0').click(); pg.wait_for_timeout(300); pg.locator('.modal button:has-text("Bearbeiten")').click(); pg.wait_for_timeout(300)
            check('Charakter-Formular: Hinweis „erste Fraktion = Hauptfraktion (Insel)“', 'Hauptfraktion' in pg.locator('.hint-main-faction').inner_text())
            pg.keyboard.press('Escape'); pg.wait_for_timeout(100)
            pg.goto(U + f'#/b/{BID2}/netz'); pg.wait_for_timeout(700)
            check('Besucher: Inseln-Schalter ja, Anordnen nein', pg.locator('.islands-btn').count() == 1 and pg.locator('.arrange-btn').count() == 0)
            ctx.close()
            ctx = context(**MOBILE); pg = page(ctx)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            check('Handy: Werkzeugleiste mit neuen Knöpfen ohne seitliches Scrollen', pg.evaluate('document.documentElement.scrollWidth') <= 375 and pg.locator('.islands-btn').is_visible())
            pg.screenshot(path=os.path.join(OUT, 'handy_netz_inseln.png'))
            ctx.close()

        # ================= 9. Ersteller übertragen (seit 2.8) =================
        def transfer_owner(mobile):
            tag = 'Handy' if mobile else 'Desktop'
            ctx = context(**MOBILE) if mobile else context(); pg = page(ctx)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(700)
            pg.locator('.share-btn').click(); pg.wait_for_timeout(500)
            mem = pg.locator('.modal .member')
            check(f'Übertragen {tag}: Mitgliederliste mit Ersteller + 2 Besuchern', mem.count() == 3 and 'Ersteller (du)' in mem.nth(0).inner_text() and 'test_ersteller' in mem.nth(0).inner_text()
                  and mem.nth(0).locator('.transfer-btn').count() == 0 and pg.locator('.modal .transfer-btn').count() == 2, [mem.nth(i).inner_text() for i in range(mem.count())])
            check(f'Übertragen {tag}: Knopf je Besucher mit Namen (barrierefrei)', pg.locator('.modal button[aria-label="test_besucher zum Ersteller machen"]').count() == 1
                  and pg.locator('.modal button[aria-label="さくら zum Ersteller machen"]').count() == 1)
            check(f'Übertragen {tag}: Teilen-Dialog passt in die Breite', pg.evaluate('document.documentElement.scrollWidth') <= (375 if mobile else 1200))
            pg.screenshot(path=os.path.join(OUT, f'mitglieder_{tag.lower()}.png'))
            pg.locator('.modal button[aria-label="test_besucher zum Ersteller machen"]').click(); pg.wait_for_timeout(300)
            yes = pg.locator('.modal .transfer-yes')
            check(f'Übertragen {tag}: Rückfrage mit Namen und Folgen', pg.locator('.modal h2').inner_text() == 'Ersteller übertragen?' and 'test_besucher' in pg.inner_text('.modal')
                  and 'nur noch ansehen' in pg.inner_text('.modal'))
            check(f'Übertragen {tag}: Bestätigen erst nach Häkchen möglich', yes.is_disabled())
            check(f'Übertragen {tag}: Rückfrage passt in die Breite', pg.evaluate('document.documentElement.scrollWidth') <= (375 if mobile else 1200))
            pg.screenshot(path=os.path.join(OUT, f'uebertragen_{tag.lower()}.png'))
            pg.locator('.modal button:has-text("Abbrechen")').click(); pg.wait_for_timeout(500)
            check(f'Übertragen {tag}: „Abbrechen“ -> zurück zum Teilen-Dialog, nichts übertragen', pg.locator('.modal h2').inner_text() == 'Zum Board einladen'
                  and not [c for c in pg.evaluate('window.__calls') if c[0] == 'rpc' and c[1] == 'transfer_board_owner'])
            if not mobile:  # Fehler vom Server -> deutsche Meldung, nichts ändert sich
                pg.evaluate("window.__transferFail = 'new_owner_no_access'")
                pg.locator('.modal button[aria-label="さくら zum Ersteller machen"]').click(); pg.wait_for_timeout(300)
                pg.locator('.modal .transfer-ok').check(); pg.locator('.modal .transfer-yes').click(); pg.wait_for_timeout(400)
                check('Übertragen: Server lehnt ab -> deutsche Meldung, Board bleibt bearbeitbar', 'muss es zuerst über den Einladungslink öffnen' in pg.inner_text('body')
                      and pg.evaluate(f"window.__db.boards.find(b => b.id === '{BID}').owner_id") == 'u-owner' and pg.locator('.share-btn').count() == 1)
                pg.evaluate('window.__transferFail = null'); pg.keyboard.press('Escape'); pg.wait_for_timeout(100)
                pg.locator('.share-btn').click(); pg.wait_for_timeout(500)
                pg.locator('.modal button[aria-label="test_besucher zum Ersteller machen"]').click(); pg.wait_for_timeout(300)
            else:
                pg.locator('.modal button[aria-label="test_besucher zum Ersteller machen"]').click(); pg.wait_for_timeout(300)
            pg.locator('.modal .transfer-ok').check()
            check(f'Übertragen {tag}: nach Häkchen bestätigbar', not pg.locator('.modal .transfer-yes').is_disabled())
            pg.locator('.modal .transfer-yes').click(); pg.wait_for_timeout(900)
            rpc = [c for c in pg.evaluate('window.__calls') if c[0] == 'rpc' and c[1] == 'transfer_board_owner']
            check(f'Übertragen {tag}: Server-Funktion mit Board und neuem Ersteller aufgerufen', rpc and rpc[-1][2] == {'p_board': BID, 'p_new_owner': 'u-vis'}, rpc)
            check(f'Übertragen {tag}: Dialog zu, Board jetzt nur ansehen (von test_besucher)', pg.locator('.modal').count() == 0 and 'Nur ansehen' in pg.inner_text('.topbar')
                  and 'test_besucher' in pg.inner_text('.topbar') and pg.locator('.share-btn').count() == 0 and pg.locator('.arrange-btn').count() == 0)
            pg.goto(U + '#/'); pg.wait_for_timeout(700)
            check(f'Übertragen {tag}: Board unter „Mit mir geteilt“, nicht mehr unter „Meine Boards“', pg.locator('.board-card.shared:has-text("Testprojekt")').count() == 1
                  and pg.locator('.board-card:not(.shared):has-text("Testprojekt")').count() == 0)
            ctx.close()

        # ================= 10. Fraktions-Vorschläge: wischen statt sofort wählen (seit 2.9) =================
        def faction_suggest(mobile):
            tag = 'Handy' if mobile else 'Desktop'
            ctx = context(**MOBILE) if mobile else context(); pg = page(ctx)
            pg.evaluate(f"""for (let i = 0; i < 12; i++) window.__db.factions.push({{ id: 'fx' + i, board_id: '{BID}', name: 'Fraktion ' + String(i).padStart(2, '0'), color: '#336699' }});""")
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            pg.locator('.node[data-char="c2"]').click(); pg.wait_for_timeout(300)
            pg.locator('.modal button:has-text("Bearbeiten")').click(); pg.wait_for_timeout(300)
            chips = lambda: pg.locator('.modal .picker .chip').count()
            pg.locator('.modal .chip-input').click(); pg.wait_for_timeout(200)
            lst = pg.locator('.modal .suggest')
            check(f'Fraktions-Vorschläge {tag}: Liste offen und scrollbar', lst.is_visible() and lst.evaluate('e => e.scrollHeight > e.clientHeight') and chips() == 0)
            if mobile:
                cdp = ctx.new_cdp_session(pg)  # echte Touch-Ereignisse (Finger aufsetzen, wischen, loslassen)
                touch = lambda t, x=0, y=0: cdp.send('Input.dispatchTouchEvent', {'type': t, 'touchPoints': [] if t == 'touchEnd' else [{'x': x, 'y': y}]})
                bb = lst.locator('li').nth(4).bounding_box(); x0, y0 = bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2
                touch('touchStart', x0, y0)
                for i in range(1, 11): touch('touchMove', x0, y0 - i * 12); pg.wait_for_timeout(16)
                touch('touchEnd'); pg.wait_for_timeout(400)
                check('Fraktions-Vorschläge Handy: Wischen scrollt die Liste und wählt nichts aus', chips() == 0 and lst.is_visible() and lst.evaluate('e => e.scrollTop') > 20, [chips(), lst.evaluate('e => e.scrollTop')])
                li = lst.locator('li').nth(3); name = li.inner_text(); bb = li.bounding_box()
                touch('touchStart', bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2); touch('touchEnd')
                pg.wait_for_timeout(400)
                check('Fraktions-Vorschläge Handy: Antippen wählt die Fraktion', chips() == 1 and name in pg.locator('.modal .picker .chip').first.inner_text(), [chips(), name])
                check('Fraktions-Vorschläge Handy: Formular passt in die Breite', pg.evaluate('document.documentElement.scrollWidth') <= 375)
            else:
                lst.locator('li').first.hover(); pg.mouse.down(); pg.wait_for_timeout(100)
                check('Fraktions-Vorschläge Desktop: Maustaste drücken allein wählt noch nicht', chips() == 0)
                pg.mouse.up(); pg.wait_for_timeout(300)
                check('Fraktions-Vorschläge Desktop: Klick wählt, Fokus bleibt im Eingabefeld', chips() == 1 and pg.evaluate("document.activeElement.classList.contains('chip-input')"))
                pg.keyboard.press('ArrowDown'); pg.keyboard.press('Enter'); pg.wait_for_timeout(200)
                check('Fraktions-Vorschläge Desktop: Tastatur (Pfeil + Enter) wählt weiter', chips() == 2)
            ctx.close()

        # ================= 11. Titelbild (seit 2.10) =================
        def cover():
            import base64
            ctx = context(); pg = page(ctx)
            card = lambda name: pg.locator(f'.board-card:has(h3:text-is("{name}"))')
            check('Titelbild: Knopf nur auf eigener Board-Karte, anfangs kein Bild', card('Testprojekt').locator('.cover-btn').count() == 1 and card('Testprojekt').locator('img.board-cover').count() == 0)
            card('Testprojekt').locator('.cover-btn').click(); pg.wait_for_timeout(300)
            check('Titelbild: Dialog ohne Bild', pg.locator('.modal h2').inner_text() == 'Titelbild' and 'Noch kein Titelbild' in pg.inner_text('.modal') and not pg.locator('.modal button:has-text("Entfernen")').is_visible())
            pg.set_input_files('.modal input[type=file]', {'name': 'c.png', 'mimeType': 'image/png', 'buffer': PNG}); pg.wait_for_timeout(800)
            cp = pg.evaluate(f"window.__db.boards.find(b => b.id === '{BID}').cover_path") or ''
            check('Titelbild: hochgeladen und gespeichert (eigener Ordner, cover-<uuid>.jpg)', re.fullmatch(BID + r'/cover-[0-9a-f-]{36}\.jpg', cp) is not None, cp)
            check('Titelbild: Vorschau + „Entfernen“ im Dialog', pg.locator('.modal .cover-preview img').count() == 1 and pg.locator('.modal button:has-text("Entfernen")').is_visible())
            pg.locator('.modal button:has-text("Fertig")').click(); pg.wait_for_timeout(700)
            img = card('Testprojekt').locator('img.board-cover')
            check('Titelbild: erscheint auf der Board-Karte (signierte Adresse)', img.count() == 1 and cp in urllib.parse.unquote(img.get_attribute('src') or ''))
            card('Testprojekt').locator('.cover-btn').click(); pg.wait_for_timeout(300)
            pg.set_input_files('.modal input[type=file]', {'name': 'd.png', 'mimeType': 'image/png', 'buffer': PNG}); pg.wait_for_timeout(800)
            cp2 = pg.evaluate(f"window.__db.boards.find(b => b.id === '{BID}').cover_path") or ''
            check('Titelbild: ersetzen gibt neue Datei', cp2 and cp2 != cp)
            pg.locator('.modal button:has-text("Entfernen")').click(); pg.wait_for_timeout(500)
            check('Titelbild: entfernen', pg.evaluate(f"window.__db.boards.find(b => b.id === '{BID}').cover_path") is None and 'Noch kein Titelbild' in pg.inner_text('.modal'))
            pg.keyboard.press('Escape'); pg.wait_for_timeout(700)
            check('Titelbild: nach Entfernen kein Bild auf der Karte', card('Testprojekt').locator('img.board-cover').count() == 0)
            # Besucher sieht das Titelbild eines geteilten Boards, kann es aber nicht ändern
            pg.evaluate(f"""(() => {{ const b = window.__db.boards.find(x => x.id === '{BID2}'); b.cover_path = '{BID2}/cover-11111111-2222-4333-8444-555555555555.jpg';
                window.__db.board_visits.push({{ user_id: 'u-owner', board_id: '{BID2}', visited_at: '2026-11-22T10:00:00Z' }}); }})()""")
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(400); pg.goto(U + '#/'); pg.wait_for_timeout(700)
            sh = pg.locator('.board-card.shared')
            check('Titelbild: auch bei „Mit mir geteilt“ sichtbar, dort ohne Ändern-Knopf', sh.locator('img.board-cover').count() == 1 and sh.locator('.cover-btn').count() == 0)
            # Import mit Titelbild
            doc = {'format': 'charakter-netz', 'version': 2, 'name': 'Import mit Titelbild', 'cover': {'src': 'data:image/png;base64,' + base64.b64encode(PNG).decode()},
                   'factions': [], 'characters': [{'id': 'a', 'name': 'A', 'x': 0, 'y': 0}], 'links': []}
            pg.set_input_files('input[type=file][accept*="json"]', {'name': 'x.json', 'mimeType': 'application/json', 'buffer': json.dumps(doc).encode()}); pg.wait_for_timeout(1500)
            nb = pg.evaluate("window.__db.boards.find(b => b.name === 'Import mit Titelbild')") or {}
            check('Titelbild: Import übernimmt das Titelbild', re.fullmatch(re.escape(nb.get('id', '-')) + r'/cover-[0-9a-f-]{36}\.jpg', nb.get('cover_path') or '') is not None, nb.get('cover_path'))
            ctx.close()
            ctx = context(**MOBILE); pg = page(ctx)
            pg.locator('.board-card:has(h3:text-is("Testprojekt")) .cover-btn').click(); pg.wait_for_timeout(300)
            check('Titelbild Handy: Dialog passt in die Breite', pg.evaluate('document.documentElement.scrollWidth') <= 375 and pg.locator('.modal .cover-preview').is_visible())
            ctx.close()

        # ================= 12. Offener Dialog sperrt den Hintergrund (seit 2.10) =================
        def modal_lock(mobile):
            tag = 'Handy' if mobile else 'Desktop'
            ctx = context(**MOBILE) if mobile else context(); pg = page(ctx)
            pg.evaluate(f"""for (let i = 0; i < 12; i++) window.__db.factions.push({{ id: 'fy' + i, board_id: '{BID}', name: 'Gruppe ' + String(i).padStart(2, '0'), color: '#996633' }});""")
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            vp = lambda: pg.evaluate("document.querySelector('.canvas svg > g').getAttribute('transform')")
            pg.locator('.node[data-char="c2"]').click(); pg.wait_for_timeout(300)
            pg.locator('.modal button:has-text("Bearbeiten")').click(); pg.wait_for_timeout(300)
            t0 = vp()
            check(f'Dialog {tag}: Hintergrund gesperrt (Klasse modal-open, Seite scrollt nicht)', pg.evaluate("document.documentElement.classList.contains('modal-open') && getComputedStyle(document.body).overflow === 'hidden'"))
            moved = lambda: pg.evaluate('[document.scrollingElement.scrollTop, Math.round(window.visualViewport.pageTop)]')
            if mobile:
                cdp = ctx.new_cdp_session(pg)
                touch = lambda t, x=0, y=0: cdp.send('Input.dispatchTouchEvent', {'type': t, 'touchPoints': [] if t == 'touchEnd' else [{'x': x, 'y': y}]})
                def swipe(x, y, dy):
                    touch('touchStart', x, y)
                    for i in range(1, 13): touch('touchMove', x, y + dy * i / 12); pg.wait_for_timeout(16)
                    touch('touchEnd'); pg.wait_for_timeout(300)
                swipe(187, 30, 300); swipe(187, 30, -300)  # auf dem abgedunkelten Hintergrund wischen
                check('Dialog Handy: Wischen auf dem Hintergrund bewegt nichts', vp() == t0 and moved() == [0, 0], [vp(), t0, moved()])
                bb = pg.locator('.modal-body').bounding_box()
                for _ in range(3): swipe(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] - 20, -400)
                check('Dialog Handy: Formular scrollt bis zum Ende, Hintergrund bleibt stehen', pg.locator('.modal-body').evaluate('e => e.scrollHeight <= e.clientHeight || e.scrollTop > 0') and vp() == t0 and moved() == [0, 0], [moved(), pg.locator('.modal-body').evaluate('e => [e.scrollHeight, e.clientHeight, e.scrollTop]')])
                pg.locator('.modal .chip-input').click(); pg.wait_for_timeout(300)
                body0 = pg.locator('.modal-body').evaluate('e => e.scrollTop')
                lb = pg.locator('.modal .suggest').bounding_box()
                for _ in range(3): swipe(lb['x'] + lb['width'] / 2, lb['y'] + lb['height'] - 15, -300)
                check('Dialog Handy: Wischen über das Ende der Vorschläge hinaus bewegt das Formular nicht', pg.locator('.modal .suggest').evaluate('e => e.scrollTop') > 0
                      and abs(pg.locator('.modal-body').evaluate('e => e.scrollTop') - body0) <= 1 and pg.locator('.modal .picker .chip').count() == 0, [body0, pg.locator('.modal-body').evaluate('e => e.scrollTop')])
                fs = pg.locator('.modal .chip-input').evaluate('e => parseFloat(getComputedStyle(e).fontSize)')
                check('Dialog Handy: Eingabefelder 16 px (iPhone zoomt die Seite sonst heran)', fs >= 16 and pg.locator('.modal input[type=text]').first.evaluate('e => parseFloat(getComputedStyle(e).fontSize)') >= 16, fs)
            else:
                pg.mouse.move(40, 400); pg.mouse.wheel(0, 600); pg.wait_for_timeout(300)
                check('Dialog Desktop: Mausrad auf dem Hintergrund zoomt das Netz nicht', vp() == t0)
            pg.keyboard.press('Escape'); pg.wait_for_timeout(150)
            if pg.locator('.modal').count(): pg.keyboard.press('Escape'); pg.wait_for_timeout(150)  # erstes Escape schließt nur die Vorschläge
            check(f'Dialog {tag}: nach dem Schließen ist der Hintergrund wieder frei', not pg.evaluate("document.documentElement.classList.contains('modal-open')") and pg.locator('.modal').count() == 0)
            ctx.close()

        # ================= 13. Handy: Netz lesbar, Bedienelemente groß genug (seit 2.10) =================
        def mobile_size():
            ctx = context(**MOBILE); pg = page(ctx)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(900)
            k = lambda: float(re.findall(r'scale\(([-\d.]+)\)', pg.evaluate("document.querySelector('.canvas svg > g').getAttribute('transform')"))[0])
            check(f'Handy-Netz: Start-Zoom lesbar (≥ 0,6 statt alles winzig, ist {k():.2f})', k() >= 0.6 - 1e-6)
            cr = pg.locator('.canvas').bounding_box(); nb = pg.locator('.node[data-char="c0"] .node-bg').bounding_box()
            check('Handy-Netz: wichtigster Charakter (meiste Verbindungen) im Bild und gut antippbar', cr['x'] <= nb['x'] and nb['x'] + nb['width'] <= cr['x'] + cr['width'] and nb['width'] >= 36, nb)
            nh = pg.locator('.node[data-char="c0"] .node-name').evaluate('e => e.getBoundingClientRect().height')
            check(f'Handy-Netz: Namen lesbar (Höhe {nh:.1f} px ≥ 11)', nh >= 11)
            pg.get_by_role('button', name='Alles zeigen').click(); pg.wait_for_timeout(300)
            inside = pg.evaluate("""() => { const r = document.querySelector('.canvas').getBoundingClientRect(); return [...document.querySelectorAll('.node .node-bg')].every(n => { const b = n.getBoundingClientRect(); return b.left >= r.left - 1 && b.right <= r.right + 1 && b.top >= r.top - 1 && b.bottom <= r.bottom + 1; }); }""")
            check('Handy-Netz: „Alles zeigen“ passt weiterhin alles ein', inside and k() < 0.6)
            hs = pg.evaluate("[...document.querySelectorAll('.toolbar .btn')].filter(b => b.offsetParent).map(b => b.getBoundingClientRect().height)")
            check(f'Handy: Knöpfe groß genug zum Antippen (kleinster {min(hs):.0f} px ≥ 38)', hs and min(hs) >= 38, hs)
            fs = pg.evaluate('parseFloat(getComputedStyle(document.body).fontSize)')
            check('Handy: Grundschrift 16 px', fs >= 16, fs)
            check('Handy: Netz-Ansicht ohne seitliches Scrollen', pg.evaluate('document.documentElement.scrollWidth') <= 375)
            pg.screenshot(path=os.path.join(OUT, 'handy_netz_lesbar.png'))
            ctx.close()

        # ================= 13. Bearbeitungsrechte + Notizzettel (seit 2.11) =================
        def rights(mobile):
            tag = 'Handy' if mobile else 'Desktop'; W = 375 if mobile else 1200
            ctx = context(**MOBILE) if mobile else context(); pg = page(ctx)
            visit = lambda u: pg.evaluate(f"(window.__db.board_visits.find(v => v.board_id === '{BID}' && v.user_id === '{u}') || {{}}).can_edit")
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(700)
            pg.locator('.share-btn').click(); pg.wait_for_timeout(500)
            row = lambda name: pg.locator(f'.modal li.member:has(strong:text-is("{name}"))')
            allcb = pg.locator('.modal input.all-edit')
            check(f'Rechte {tag}: Teilen-Dialog mit „Alle Mitglieder dürfen bearbeiten“ (aus) und Schalter je Mitglied',
                  allcb.count() == 1 and not allcb.is_checked() and row('test_besucher').locator('.edit-toggle input').count() == 1
                  and row('さくら').locator('.edit-toggle input').count() == 1 and pg.locator('.modal li.member.owner .edit-toggle').count() == 0)
            check(f'Rechte {tag}: Mitglieder anfangs „nur ansehen“', 'nur ansehen' in row('test_besucher').inner_text() and not row('test_besucher').locator('.edit-toggle input').is_checked())
            row('test_besucher').locator('.edit-toggle').click(); pg.wait_for_timeout(400)
            check(f'Rechte {tag}: Bearbeiten für test_besucher erlaubt (gespeichert)', visit('u-vis') is True and 'darf bearbeiten' in row('test_besucher').inner_text() and visit('u-jp') is False)
            row('test_besucher').locator('.edit-toggle').click(); pg.wait_for_timeout(400)
            check(f'Rechte {tag}: wieder entzogen', visit('u-vis') is False and 'nur ansehen' in row('test_besucher').inner_text())
            pg.locator('.modal .all-edit-row').click(); pg.wait_for_timeout(500)
            check(f'Rechte {tag}: „Alle Mitglieder dürfen bearbeiten“ gespeichert, Einzel-Schalter an + gesperrt',
                  pg.evaluate(f"window.__db.boards.find(b => b.id === '{BID}').members_can_edit") is True
                  and row('さくら').locator('.edit-toggle input').is_checked() and row('さくら').locator('.edit-toggle input').is_disabled()
                  and 'ansehen und bearbeiten' in pg.inner_text('.modal .form > p'))
            check(f'Rechte {tag}: Dialog passt in die Breite', pg.evaluate('document.documentElement.scrollWidth') <= W
                  and pg.evaluate("(() => { const m = document.querySelector('.modal'); return m.scrollWidth <= m.clientWidth + 1; })()"))
            pg.screenshot(path=os.path.join(OUT, f'rechte_teilen_{tag.lower()}.png'))
            pg.locator('.modal .all-edit-row').click(); pg.wait_for_timeout(500)
            check(f'Rechte {tag}: „Alle“ wieder aus', pg.evaluate(f"window.__db.boards.find(b => b.id === '{BID}').members_can_edit") is False and not row('さくら').locator('.edit-toggle input').is_disabled())
            pg.keyboard.press('Escape')
            # Sicht als Mitglied auf dem fremden Board 東京の物語 (Ersteller 山田太郎)
            pg.evaluate(f"""(() => {{ const d = window.__db; d.board_visits.push({{ user_id: 'u-owner', board_id: '{BID2}', visited_at: '2026-11-22T10:00:00Z', can_edit: false }});
                d.characters.push({{ id: 'x1', board_id: '{BID2}', name: '太郎', short: '', info: '', place: '', image_path: null, x: 0, y: 0, map_x: null, map_y: null, dead: false }},
                                  {{ id: 'x2', board_id: '{BID2}', name: '花子', short: '', info: '', place: '', image_path: null, x: 220, y: 40, map_x: null, map_y: null, dead: false }});
                d.character_notes.push({{ id: 'n-x1', board_id: '{BID2}', character_id: 'x1', kind: 'decision', body: 'Gruppe: Wir helfen ihm', author_id: 'u-other', author_name: '山田太郎', created_at: '2026-11-22T11:00:00Z' }}); }})()""")
            def as_member(can_edit, all_edit):
                pg.evaluate(f"""(() => {{ const d = window.__db; d.board_visits.find(v => v.board_id === '{BID2}' && v.user_id === 'u-owner').can_edit = {str(can_edit).lower()};
                    d.boards.find(b => b.id === '{BID2}').members_can_edit = {str(all_edit).lower()}; }})()""")
                pg.goto(U + '#/'); pg.wait_for_timeout(500); pg.goto(U + f'#/b/{BID2}/netz'); pg.wait_for_timeout(800)
            as_member(False, False)
            check(f'Rechte {tag}: ohne Recht „Nur ansehen“, keine Bearbeiten-Knöpfe', 'Nur ansehen' in pg.inner_text('.topbar') and pg.locator('.share-btn').count() == 0
                  and pg.locator('.toolbar button:has-text("Charakter")').count() == 0)
            check(f'Rechte {tag}: Zettel auch beim Ansehen sichtbar', pg.locator('.note-group[data-char="x1"] .note').count() == 1)
            pg.locator('.node[data-char="x1"]').click(); pg.wait_for_timeout(400)
            check(f'Rechte {tag}: Nur-Ansehen-Infokarte zeigt Zettel ohne Entfernen/Anheften', pg.locator('.modal .sticky').count() == 1 and 'Gruppe: Wir helfen ihm' in pg.inner_text('.modal')
                  and '山田太郎' in pg.inner_text('.modal .sticky') and pg.locator('.modal .sticky-x').count() == 0 and pg.locator('.modal .add-note').count() == 0
                  and pg.locator('.modal button:has-text("Bearbeiten")').count() == 0)
            pg.keyboard.press('Escape')
            for ce, ae, how in [(True, False, 'einzeln erlaubt'), (False, True, '„Alle Mitglieder“')]:
                as_member(ce, ae)
                check(f'Rechte {tag}: Mitglied ({how}) sieht „✏️ Bearbeiten“, aber keinen Teilen-Knopf', 'Bearbeiten' in pg.inner_text('.topbar .badge') and pg.locator('.share-btn').count() == 0)
                check(f'Rechte {tag}: Mitglied ({how}) hat Werkzeuge zum Bearbeiten', pg.locator('.toolbar button:has-text("Charakter")').count() == 1
                      and pg.locator('.toolbar button:has-text("Fraktionen")').count() == 1 and pg.locator('.arrange-btn').count() == 1)
            pg.locator('.node[data-char="x2"]').click(); pg.wait_for_timeout(400)
            check(f'Rechte {tag}: Mitglied mit Recht kann bearbeiten und Zettel anheften', pg.locator('.modal button:has-text("Bearbeiten")').count() == 1 and pg.locator('.modal .add-note').count() == 1)
            pg.locator('.modal button:has-text("Bearbeiten")').click(); pg.wait_for_timeout(300)
            pg.locator('.modal input[placeholder="Name des Charakters"]').fill('花子さん'); pg.locator('.modal button:has-text("Speichern")').click(); pg.wait_for_timeout(600)
            check(f'Rechte {tag}: Mitglied speichert Änderung', pg.evaluate("window.__db.characters.find(c => c.id === 'x2').name") == '花子さん')
            pg.goto(U + '#/'); pg.wait_for_timeout(600)
            check(f'Rechte {tag}: „Mit mir geteilt“ zeigt „darf bearbeiten“', 'darf bearbeiten' in pg.locator('.board-card.shared').inner_text())
            ctx.close()

        def notes(mobile):
            tag = 'Handy' if mobile else 'Desktop'; W = 375 if mobile else 1200
            ctx = context(**MOBILE) if mobile else context(); pg = page(ctx)
            cnt = lambda: pg.evaluate("window.__db.character_notes.filter(n => n.character_id === 'c5').length")
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            check(f'Zettel {tag}: ohne Zettel kein 📝-Schalter', pg.locator('.notes-btn').count() == 0)
            pg.evaluate("document.querySelector('.node[data-char=\"c5\"]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))"); pg.wait_for_timeout(400)
            check(f'Zettel {tag}: Infokarte mit Abschnitt „Notizzettel (0/4)“', 'Notizzettel (0/4)' in pg.text_content('.modal') and pg.locator('.modal .add-note').count() == 1)
            texts = [('guess', 'Er ist der Spion des Nordreichs'), ('decision', 'Gruppe hat beschlossen: Wir vertrauen ihm nicht'),
                     ('note', 'とても長い日本語のメモです。彼は北の国のスパイかもしれません。確認が必要です。もっと長い文章'), ('note', 'x' * 280)]
            for i, (kind, body) in enumerate(texts):
                pg.locator('.modal .add-note').click(); pg.wait_for_timeout(300)
                if i == 0:
                    check(f'Zettel {tag}: Formular mit Art (Vermutung vorgewählt) und Zeichenzähler',
                          pg.locator('.modal .note-kinds button[aria-checked=true]').get_attribute('data-kind') == 'guess' and '280 Zeichen übrig' in pg.inner_text('.modal')
                          and pg.evaluate('document.documentElement.scrollWidth') <= W)
                    pg.locator('.modal button:has-text("Anheften")').click(); pg.wait_for_timeout(300)
                    check(f'Zettel {tag}: leerer Text wird nicht gespeichert', cnt() == 0 and pg.locator('.modal textarea.note-text').count() == 1)
                pg.locator(f'.modal .note-kinds button[data-kind={kind}]').click()
                pg.locator('.modal textarea.note-text').fill(body)
                pg.locator('.modal button:has-text("Anheften")').click(); pg.wait_for_timeout(500)
            rows = pg.evaluate("window.__db.character_notes.filter(n => n.character_id === 'c5')")
            check(f'Zettel {tag}: 4 Zettel gespeichert (Art, Text, Board)', len(rows) == 4 and [r['kind'] for r in rows] == [k for k, _ in texts]
                  and rows[0]['body'] == texts[0][1] and all(r['board_id'] == BID for r in rows))
            check(f'Zettel {tag}: Infokarte zeigt 4/4, kein Anheften mehr, Hinweis', 'Notizzettel (4/4)' in pg.text_content('.modal') and pg.locator('.modal .sticky').count() == 4
                  and pg.locator('.modal .add-note').count() == 0 and 'Höchstens 4' in pg.inner_text('.modal'))
            check(f'Zettel {tag}: Verfasser und Art auf dem Zettel', 'test_ersteller' in pg.inner_text('.modal .sticky >> nth=0') and 'Vermutung' in pg.inner_text('.modal .sticky >> nth=0')
                  and 'Entscheidung' in pg.inner_text('.modal .sticky >> nth=1'))
            check(f'Zettel {tag}: Infokarte passt in die Breite', pg.evaluate("(() => { const m = document.querySelector('.modal'); return m.scrollWidth <= m.clientWidth + 1 && document.documentElement.scrollWidth <= %d; })()" % W))
            pg.screenshot(path=os.path.join(OUT, f'zettel_infokarte_{tag.lower()}.png'))
            pg.keyboard.press('Escape'); pg.wait_for_timeout(300)
            grp = pg.locator('.note-group[data-char="c5"]')
            check(f'Zettel {tag}: 4 Zettel hängen im Netz am Charakter', grp.locator('.note').count() == 4 and pg.locator('.notes-btn').count() == 1)
            geo = pg.evaluate("""(() => { const g = document.querySelector('.note-group[data-char="c5"]'); const n = document.querySelector('.node[data-char="c5"] .node-bg');
                const nr = n.getBoundingClientRect(); const rs = [...g.querySelectorAll('.note-paper')].map(r => r.getBoundingClientRect());
                const texts = [...g.querySelectorAll('.note-text')].map(t => t.getBBox().width);
                return { cx: nr.x + nr.width / 2, cy: nr.y + nr.height / 2, right: Math.min(...rs.map(r => r.x)), bottom: Math.max(...rs.map(r => r.y + r.height)), rs: rs.length,
                         overlap: rs.some((a, i) => rs.some((b, j) => i < j && a.x + 4 < b.x + b.width && b.x + 4 < a.x + a.width && a.y + 4 < b.y + b.height && b.y + 4 < a.y + a.height)),
                         maxText: Math.max(...texts), lines: Math.max(...[...g.querySelectorAll('.note-text')].map(t => t.children.length)) }; })()""")
            check(f'Zettel {tag}: Zettel oben rechts am Kreis, ohne sich zu überdecken', geo['rs'] == 4 and geo['right'] > geo['cx'] and geo['bottom'] < geo['cy'] and not geo['overlap'], geo)
            check(f'Zettel {tag}: Text passt auf den Zettel (≤ 3 Zeilen)', geo['maxText'] <= 80 and geo['lines'] <= 3, geo)
            # Beschriftungen und Namen werden nicht von Zetteln verdeckt
            pg.locator('button:has-text("Alles zeigen")').click(); pg.wait_for_timeout(200)
            for _ in range(3): pg.locator('.toolbar button:text-is("+")').click()
            pg.wait_for_timeout(400)
            ov = pg.evaluate("""(() => { const notes = [...document.querySelectorAll('.note-paper')].map(r => r.getBoundingClientRect());
                const vis = [...document.querySelectorAll('.link-label:not(.culled):not(.dim) rect'), ...document.querySelectorAll('.node:not(.name-off) .node-name')]
                  .filter(e => getComputedStyle(e.closest('.link-label, .node-name')).opacity !== '0').map(e => e.getBoundingClientRect());
                return vis.filter(a => notes.some(b => a.x + 2 < b.x + b.width && b.x + 2 < a.x + a.width && a.y + 2 < b.y + b.height && b.y + 2 < a.y + a.height)).length; })()""")
            check(f'Zettel {tag}: keine Linienbeschriftung/kein Name unter einem Zettel', ov == 0, ov)
            pg.screenshot(path=os.path.join(OUT, f'zettel_netz_{tag.lower()}.png'))
            pg.locator('button:has-text("Alles zeigen")').click(); pg.wait_for_timeout(300)
            check(f'Zettel {tag}: „Alles zeigen“ passt auch die Zettel ein', pg.evaluate("""(() => { const w = document.querySelector('.canvas').getBoundingClientRect();
                return [...document.querySelectorAll('.note-paper')].every(r => { const b = r.getBoundingClientRect(); return b.x >= w.x - 1 && b.right <= w.right + 1 && b.y >= w.y - 1 && b.bottom <= w.bottom + 1; }); })()"""))
            # Zettel antippen -> Dialog; entfernen in zwei Schritten
            grp.locator('.note >> nth=1').click(); pg.wait_for_timeout(400)
            check(f'Zettel {tag}: Antippen öffnet den Zettel', pg.locator('.modal h2').inner_text() == 'Notizzettel' and texts[1][1] in pg.inner_text('.modal'))
            pg.locator('.modal .sticky-x').click(); pg.wait_for_timeout(200)
            check(f'Zettel {tag}: Entfernen fragt nach (erster Klick)', cnt() == 4 and 'Entfernen?' in pg.inner_text('.modal .sticky-x'))
            pg.locator('.modal .sticky-x').click(); pg.wait_for_timeout(500)
            check(f'Zettel {tag}: entfernt (Server + Netz)', cnt() == 3 and pg.locator('.modal').count() == 0 and grp.locator('.note').count() == 3
                  and texts[1][1] not in [r['body'] for r in pg.evaluate("window.__db.character_notes")])
            # Tastatur
            pg.locator('.note-group[data-char="c5"] .note >> nth=0').focus(); pg.keyboard.press('Enter'); pg.wait_for_timeout(300)
            check(f'Zettel {tag}: per Tastatur erreichbar (Enter öffnet)', pg.locator('.modal h2').inner_text() == 'Notizzettel')
            pg.locator('.modal button:has-text("Zum Charakter")').click(); pg.wait_for_timeout(300)
            check(f'Zettel {tag}: „Zum Charakter“ öffnet die Infokarte (3/4, Anheften wieder möglich)', 'Notizzettel (3/4)' in pg.text_content('.modal') and pg.locator('.modal .add-note').count() == 1)
            pg.keyboard.press('Escape')
            # Charakter verschieben: Zettel wandern mit
            if not mobile:
                before = pg.locator('.note-group[data-char="c5"]').get_attribute('transform')
                bb = pg.locator('.node[data-char="c5"] .node-bg').bounding_box()
                pg.mouse.move(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2); pg.mouse.down(); pg.mouse.move(bb['x'] + 60, bb['y'] + 90, steps=6); pg.mouse.up(); pg.wait_for_timeout(400)
                c5 = pg.evaluate("window.__db.characters.find(c => c.id === 'c5')")
                check('Zettel Desktop: wandern beim Verschieben mit', pg.locator('.note-group[data-char="c5"]').get_attribute('transform') == f"translate({c5['x']},{c5['y']})" != before)
            # Auswahl blendet Zettel mit ab
            pg.locator('.legend button[data-faction="f1"]').click(); pg.wait_for_timeout(300)
            check(f'Zettel {tag}: Auswahl blendet Zettel nicht gezeigter Charaktere ab', 'dim' in (pg.locator('.note-group[data-char="c5"]').get_attribute('class') or ''))
            pg.locator('.legend button[data-faction="f1"]').click(); pg.wait_for_timeout(200)
            # Schalter an/aus, gemerkt
            pg.locator('.notes-btn').click(); pg.wait_for_timeout(200)
            check(f'Zettel {tag}: 📝 blendet Zettel aus', pg.locator('.note').count() == 0 and pg.locator('.notes-btn').get_attribute('aria-pressed') == 'false')
            pg.goto(U + f'#/b/{BID}/tabelle'); pg.wait_for_timeout(300); pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(600)
            check(f'Zettel {tag}: „aus“ bleibt gemerkt', pg.locator('.note').count() == 0 and pg.evaluate("localStorage.getItem('cn-notes')") == '0')
            pg.locator('.notes-btn').click(); pg.wait_for_timeout(200)
            check(f'Zettel {tag}: wieder an', pg.locator('.note-group[data-char="c5"] .note').count() == 3)
            # Detailstufe fern: Zettel ohne Text
            for _ in range(8): pg.locator('.toolbar button:text-is("−")').click()
            pg.wait_for_timeout(300)
            check(f'Zettel {tag}: aus der Ferne nur farbige Zettel (Text ausgeblendet)', pg.evaluate("getComputedStyle(document.querySelector('.note .note-text')).opacity") == '0')
            # Bearbeiten des Charakters behält die Zettel
            pg.evaluate("document.querySelector('.node[data-char=\"c5\"]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))"); pg.wait_for_timeout(300)
            pg.locator('.modal button:has-text("Bearbeiten")').click(); pg.wait_for_timeout(300)
            pg.locator('.modal input[placeholder="Name des Charakters"]').fill('Figur 5 neu'); pg.locator('.modal button:has-text("Speichern")').click(); pg.wait_for_timeout(600)
            check(f'Zettel {tag}: nach dem Bearbeiten des Charakters noch da', pg.locator('.note-group[data-char="c5"] .note').count() == 3)
            if not mobile:
                # Export enthält die Zettel; Import übernimmt höchstens 4 je Charakter, prüft Art und Länge
                pg.goto(U + '#/'); pg.wait_for_timeout(600)
                with pg.expect_download() as dl:
                    pg.locator('.board-card:has(h3:text-is("Testprojekt")) button:has-text("Exportieren")').click()
                data = json.loads(open(dl.value.path(), encoding='utf-8').read())
                c5 = next(c for c in data['characters'] if c['id'] == 'c5')
                check('Zettel: Export enthält die Zettel (Art, Text, Verfasser)', len(c5.get('notes', [])) == 3 and c5['notes'][0]['kind'] == 'guess' and c5['notes'][0]['author'] == 'test_ersteller')
                doc = {'format': 'charakter-netz', 'version': 2, 'name': 'Import mit Zetteln', 'factions': [], 'links': [],
                       'characters': [{'id': 'a', 'name': 'A', 'x': 0, 'y': 0, 'notes': [{'kind': 'guess', 'body': 'eins'}, {'kind': 'böse', 'body': 'zwei'}, {'kind': 'note', 'body': '   '},
                                       {'kind': 'decision', 'body': 'y' * 400}, {'kind': 'note', 'body': 'vier'}, {'kind': 'note', 'body': 'fünf'}]}]}
                pg.set_input_files('input[type=file][accept*="json"]', {'name': 'z.json', 'mimeType': 'application/json', 'buffer': json.dumps(doc).encode()}); pg.wait_for_timeout(1500)
                nb = pg.evaluate("(() => { const b = window.__db.boards.find(b => b.name === 'Import mit Zetteln'); return b ? window.__db.character_notes.filter(n => n.board_id === b.id) : null; })()") or []
                check('Zettel: Import übernimmt höchstens 4, unbekannte Art -> Notiz, leere weg, Text gekürzt',
                      [n['kind'] for n in nb] == ['guess', 'note', 'decision', 'note'] and [n['body'] for n in nb][:2] == ['eins', 'zwei'] and len(nb[2]['body']) == 280, nb)
            ctx.close()

        # ================= 14. Orte (seit 2.12) =================
        def places(mobile):
            tag = 'Handy' if mobile else 'Desktop'; W = 375 if mobile else 1200
            ctx = context(**MOBILE) if mobile else context(); pg = page(ctx)
            fits = lambda: pg.evaluate('document.documentElement.scrollWidth') <= W
            loc_ids = lambda: pg.evaluate("Object.fromEntries(window.__db.characters.filter(c => c.board_id === '%s').map(c => [c.id, c.location_id || null]))" % BID)
            ptr = {'n': 0}
            def tap_node(cid):
                """Kreis echt anklicken/antippen (falls er frei liegt), sonst per Tastatur"""
                bb = pg.locator(f'.node[data-char="{cid}"] .node-bg').bounding_box()
                x, y = bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2
                free = pg.evaluate(f"(() => {{ const e = document.elementFromPoint({x}, {y}); return !!(e && e.closest('.node[data-char=\"{cid}\"]')); }})()")
                if free:
                    ptr['n'] += 1
                    if mobile: pg.touchscreen.tap(x, y)
                    else: pg.mouse.click(x, y)
                else:
                    pg.evaluate(f"document.querySelector('.node[data-char=\"{cid}\"]').dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true }}))")
                pg.wait_for_timeout(150)
            def tap_el(sel):
                bb = pg.locator(sel).bounding_box(); x, y = bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2
                if mobile: pg.touchscreen.tap(x, y)
                else: pg.mouse.click(x, y)
                pg.wait_for_timeout(300)
            pg.goto(U + f'#/b/{BID}/netz'); pg.wait_for_timeout(800)
            pg.locator('button:has-text("Alles zeigen")').click(); pg.wait_for_timeout(200)
            cls_before = pg.locator('.node[data-char="c1"]').get_attribute('class')
            check(f'Orte {tag}: Knopf „📍 Neuer Ort“ im Netz', pg.locator('.toolbar .loc-btn').count() == 1)
            pg.locator('.toolbar .loc-btn').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: Wählen-Modus mit Leiste (Weiter/Abbrechen), andere Werkzeuge ausgeblendet',
                  pg.locator('.loc-bar .loc-next').count() == 1 and pg.locator('.loc-bar .loc-cancel').count() == 1 and pg.locator('.toolbar button:has-text("Charakter")').count() == 0
                  and 'Ort' in pg.inner_text('.hint') and fits())
            for cid in ['c1', 'c2', 'c3', 'c4', 'c3']:  # c3 zweimal -> wieder heraus
                tap_node(cid)
            check(f'Orte {tag}: Klick wählt, erneuter Klick nimmt wieder heraus', pg.locator('.node.loc-pick').count() == 3
                  and sorted(pg.evaluate("[...document.querySelectorAll('.node.loc-pick')].map(n => n.dataset.char)")) == ['c1', 'c2', 'c4']
                  and '3 gewählt' in pg.inner_text('.loc-bar') and pg.locator('.modal').count() == 0)
            check(f'Orte {tag}: Kreise echt angeklickt/angetippt', ptr['n'] >= 2, ptr)
            pg.screenshot(path=os.path.join(OUT, f'orte_waehlen_{tag.lower()}.png'))
            pg.locator('.loc-bar .loc-next').click(); pg.wait_for_timeout(400)
            check(f'Orte {tag}: Dialog „Neuer Ort“ mit den 3 Charakteren', pg.locator('.modal h2').inner_text() == '📍 Neuer Ort' and pg.locator('.modal .loc-members-list .tag').count() == 3
                  and 'Position auf der Karte' in pg.inner_text('.modal .loc-save') and fits())
            pg.locator('.modal .loc-save').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: ohne Namen nicht weiter', pg.locator('.modal h2').count() == 1 and pg.evaluate('window.__db.locations.length') == 0)
            pg.locator('.modal input.loc-name').fill('  Hafen 港  ')
            pg.locator('.modal .loc-save').click(); pg.wait_for_timeout(700)
            check(f'Orte {tag}: weiter zur Weltkarte zum Platzieren', 'karte' in pg.evaluate('location.hash') and pg.locator('.banner.loc-place').count() == 1
                  and 'Hafen 港' in pg.inner_text('.banner.loc-place') and pg.evaluate('window.__db.locations.length') == 0)
            cv = pg.locator('.canvas').bounding_box(); cx, cy = cv['x'] + cv['width'] / 2, cv['y'] + cv['height'] / 2
            if mobile: pg.touchscreen.tap(cx, cy)
            else: pg.mouse.click(cx, cy)
            pg.wait_for_timeout(700)
            locs = pg.evaluate('window.__db.locations')
            L = locs[0]['id'] if locs else None
            check(f'Orte {tag}: Ort mit Name und Kartenposition gespeichert', len(locs) == 1 and locs[0]['name'] == 'Hafen 港' and locs[0]['board_id'] == BID
                  and 0 < locs[0]['map_x'] < 1 and 0 < locs[0]['map_y'] < 1, locs)
            ids = loc_ids()
            check(f'Orte {tag}: Charaktere zugeordnet (nur die gewählten)', ids['c1'] == L and ids['c2'] == L and ids['c4'] == L and ids['c3'] is None and ids['c0'] is None, ids)
            check(f'Orte {tag}: eigene Kartenposition der Mitglieder bleibt gespeichert', pg.evaluate("window.__db.characters.find(c => c.id === 'c1').map_x") is not None)
            check(f'Orte {tag}: Karte zeigt einen Punkt mit Anzahl 3, Mitglieder nicht einzeln', pg.locator('.loc-pin').count() == 1 and pg.inner_text('.loc-pin .loc-num') == '3'
                  and pg.locator('.pin:not(.loc-pin)').count() == 2 and pg.locator('.pin[data-char="c1"]').count() == 0)
            pg.locator('.toolbar button:has-text("Alles zeigen")').click(); pg.wait_for_timeout(300)
            vis = lambda: pg.evaluate("getComputedStyle(document.querySelector('.loc-fan')).visibility")
            check(f'Orte {tag}: nach dem Speichern ist der neue Ort aufgefächert', vis() == 'visible' and 'open' in pg.locator('.loc-pin').get_attribute('class'))
            cv = pg.locator('.canvas').bounding_box()
            (pg.touchscreen.tap if mobile else pg.mouse.click)(cv['x'] + 12, cv['y'] + cv['height'] - 12); pg.wait_for_timeout(300)
            check(f'Orte {tag}: Tippen auf die freie Karte schließt ihn, Mitglieder verborgen', vis() == 'hidden' and pg.locator('.modal').count() == 0)
            if not mobile:
                pg.locator('.loc-dot').hover(); pg.wait_for_timeout(300)
                op = pg.evaluate("[...document.querySelectorAll('.loc-member')].map(m => parseFloat(getComputedStyle(m).opacity))")
                check('Orte Desktop: Darüberfahren fächert die 3 Mitglieder halbdurchsichtig auf', vis() == 'visible' and len(op) == 3 and all(0.2 < o < 0.7 for o in op), op)
                geo = pg.evaluate("""(() => { const d = document.querySelector('.loc-dot').getBoundingClientRect(); const ms = [...document.querySelectorAll('.loc-member .pin-dot')].map(m => m.getBoundingClientRect());
                    return { sep: ms.every(m => !(m.x < d.right && d.x < m.right && m.y < d.bottom && d.y < m.bottom)),
                             apart: ms.every((a, i) => ms.every((b, j) => i >= j || !(a.x + 2 < b.right && b.x + 2 < a.right && a.y + 2 < b.bottom && b.y + 2 < a.bottom))) }; })()""")
                check('Orte Desktop: Mitglieder um den Punkt, ohne sich zu überdecken', geo['sep'] and geo['apart'], geo)
                ov = pg.evaluate("(() => { const n = document.querySelector('.loc-pin .loc-name').getBoundingClientRect(); return [...document.querySelectorAll('.loc-member')].filter(m => { const r = m.querySelector('.pin-dot').getBoundingClientRect(); return r.x < n.right && n.x < r.right && r.y < n.bottom && n.y < r.bottom; }).length; })()")
                check('Orte Desktop: Ortsname überdeckt beim Auffächern kein Mitglied', ov == 0, ov)
                pg.screenshot(path=os.path.join(OUT, 'orte_karte_hover_desktop.png'))
                m = pg.locator('.loc-member[data-char="c2"] .pin-dot').bounding_box()
                pg.mouse.move(m['x'] + m['width'] / 2, m['y'] + m['height'] / 2, steps=6); pg.wait_for_timeout(250)
                check('Orte Desktop: Weg zum Mitglied hält den Fächer offen, Mitglied wird deutlicher', vis() == 'visible'
                      and pg.evaluate("parseFloat(getComputedStyle(document.querySelector('.loc-member[data-char=\"c2\"]')).opacity)") > 0.8)
                pg.mouse.down(); pg.mouse.up(); pg.wait_for_timeout(400)
                check('Orte Desktop: Klick auf Mitglied öffnet dessen Infokarte', pg.locator('.modal h2').inner_text() == 'Charakter' and 'Figur 2' in pg.inner_text('.modal')
                      and 'Hafen 港' in pg.inner_text('.modal .loc-tag'))
                pg.keyboard.press('Escape'); pg.mouse.move(5, 300); pg.wait_for_timeout(250)
                check('Orte Desktop: Maus weg -> wieder nur der Punkt (Klick hält den Fächer nicht offen)', vis() == 'hidden')
                pg.locator('.loc-pin').focus(); pg.keyboard.press('Tab'); pg.keyboard.press('Shift+Tab'); pg.wait_for_timeout(200)
                check('Orte Desktop: Tastatur-Fokus fächert auf', vis() == 'visible')
                pg.keyboard.press('Enter'); pg.wait_for_timeout(300)
                check('Orte Desktop: Enter öffnet den Ort', pg.locator('.modal h2').inner_text() == 'Ort')
                pg.keyboard.press('Escape'); pg.evaluate('document.activeElement.blur()'); pg.wait_for_timeout(200)
                tap_el('.loc-dot')
            else:
                tap_el('.loc-dot')
                check('Orte Handy: erstes Antippen fächert auf (ohne Dialog)', vis() == 'visible' and pg.locator('.modal').count() == 0
                      and 'open' in pg.locator('.loc-pin').get_attribute('class'))
                pg.screenshot(path=os.path.join(OUT, 'orte_karte_offen_handy.png'))
                tap_el('.loc-dot')
            check(f'Orte {tag}: Punkt öffnet den Ort (Name, Mitglieder)', pg.locator('.modal h2').inner_text() == 'Ort' and 'Hafen 港' in pg.inner_text('.modal')
                  and pg.locator('.modal .link-list li').count() == 3 and pg.locator('.modal .loc-edit').count() == 1 and fits())
            pg.keyboard.press('Escape'); pg.locator('.toolbar button:text-is("−")').click(); pg.wait_for_timeout(200)
            k0 = pg.locator('.map-inner').get_attribute('style')
            pg.locator('.toolbar .loc-list-btn').click(); pg.wait_for_timeout(300); pg.locator('.modal .loc-list button').click(); pg.wait_for_timeout(300)
            pg.locator('.modal .loc-show').click(); pg.wait_for_timeout(500)
            check(f'Orte {tag}: „Auf Weltkarte zeigen“ im Ort zentriert und fächert auf', pg.locator('.modal').count() == 0 and k0 != pg.locator('.map-inner').get_attribute('style')
                  and vis() == 'visible' and abs(pg.evaluate("(() => { const d = document.querySelector('.loc-dot').getBoundingClientRect(), c = document.querySelector('.canvas').getBoundingClientRect(); return (d.x + d.width / 2) - (c.x + c.width / 2); })()")) < 4)
            tap_el('.loc-dot')
            check(f'Orte {tag}: Ort wieder geöffnet (aufgefächert: ein Antippen genügt)', pg.locator('.modal h2').inner_text() == 'Ort')
            pg.locator('.modal .loc-focus').click(); pg.wait_for_timeout(600)
            dim = pg.evaluate("Object.fromEntries([...document.querySelectorAll('.node')].map(n => [n.dataset.char, n.classList.contains('dim')]))")
            check(f'Orte {tag}: „Im Netz zeigen“ zeigt nur die Charaktere des Ortes', 'netz' in pg.evaluate('location.hash') and not dim['c1'] and not dim['c2'] and not dim['c4'] and dim['c3'] and dim['c0']
                  and '3/31' in pg.inner_text('.focus-btn'))
            check(f'Orte {tag}: Ort in der Legende (getrennt von Fraktionen, gedrückt)', pg.locator('.legend .legend-loc').count() == 1 and pg.locator('.legend .legend-loc').get_attribute('aria-pressed') == 'true'
                  and pg.locator('.legend .legend-head').inner_text() == 'Orte')
            check(f'Orte {tag}: Aussehen der Charaktere im Netz unverändert', pg.locator('.node[data-char="c1"]').get_attribute('class').replace(' picked', '') == cls_before.replace(' picked', '')
                  and pg.locator('.node.loc-pick').count() == 0)
            pg.locator('.legend .legend-loc').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: erneuter Klick in der Legende hebt auf', pg.locator('.node.dim').count() == 0 and pg.locator('.legend .legend-loc').get_attribute('aria-pressed') == 'false')
            pg.locator('.legend .legend-loc').click(); pg.wait_for_timeout(200)
            pg.locator('.legend button[data-faction="f1"]').click(); pg.wait_for_timeout(200)
            check(f'Orte {tag}: Fraktion in der Legende ersetzt die Ortsauswahl', pg.locator('.legend .legend-loc').get_attribute('aria-pressed') == 'false')
            pg.locator('.focus-clear').click(); pg.wait_for_timeout(200)
            pg.locator('.focus-btn').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: Auswahl-Fenster hat Abschnitt „Orte“', pg.locator('.focus-panel .lchip').count() == 1 and 'Orte' in pg.inner_text('.focus-panel'))
            pg.locator('.focus-panel .lchip').click(); pg.wait_for_timeout(200)
            check(f'Orte {tag}: Ort im Auswahl-Fenster wählen', pg.locator('.node:not(.dim)').count() == 3)
            pg.locator('.focus-panel input[data-opt="lNb"]').check(); pg.wait_for_timeout(200)
            check(f'Orte {tag}: „Mit ihren Verbindungen“ zeigt auch Verbundene', pg.locator('.node:not(.dim)').count() > 3)
            pg.locator('.focus-panel button:has-text("Alles zurücksetzen")').click(); pg.locator('.focus-panel .icon-btn').click(); pg.wait_for_timeout(200)
            # Neuer/anderer Charakter über das Formular zuordnen
            pg.evaluate("document.querySelector('.node[data-char=\"c5\"]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))"); pg.wait_for_timeout(300)
            pg.locator('.modal button:has-text("Bearbeiten")').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: Formular hat Auswahl „Ort“', pg.locator('.modal select.loc-select option').count() == 2 and fits())
            pg.locator('.modal select.loc-select').select_option(L); pg.wait_for_timeout(100)
            check(f'Orte {tag}: Formular zeigt, dass die Position vom Ort kommt', 'Hafen 港' in pg.inner_text('.modal fieldset'))
            pg.locator('.modal button:has-text("Speichern")').click(); pg.wait_for_timeout(500)
            check(f'Orte {tag}: Zuordnung über das Formular gespeichert', loc_ids()['c5'] == L)
            pg.locator('.toolbar button:has-text("＋ Charakter")').click()
            cv = pg.locator('.canvas').bounding_box()
            (pg.touchscreen.tap if mobile else pg.mouse.click)(cv['x'] + 30, cv['y'] + cv['height'] - 30); pg.wait_for_timeout(300)
            pg.fill('.modal input[placeholder="Name des Charakters"]', 'Neuling'); pg.locator('.modal select.loc-select').select_option(L)
            pg.locator('.modal button:has-text("Erstellen")').click(); pg.wait_for_timeout(500)
            nid = pg.evaluate("(window.__db.characters.find(c => c.name === 'Neuling') || {}).id")
            check(f'Orte {tag}: neuer Charakter direkt einem Ort zugeordnet', nid and loc_ids()[nid] == L)
            pg.locator('.toolbar button:has-text("✋ Bewegen")').click()
            # Infokarte -> „Auf Weltkarte zeigen“ zeigt den Ort aufgefächert
            pg.evaluate("document.querySelector('.node[data-char=\"c1\"]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))"); pg.wait_for_timeout(300)
            pg.locator('.modal button:has-text("Auf Weltkarte zeigen")').click(); pg.wait_for_timeout(700)
            check(f'Orte {tag}: „Auf Weltkarte zeigen“ öffnet den Ort mit hervorgehobenem Charakter', pg.inner_text('.loc-pin .loc-num') == '5' and vis() == 'visible'
                  and 'focus' in pg.locator('.loc-member[data-char="c1"]').get_attribute('class'))
            check(f'Orte {tag}: „Noch nicht auf der Karte“ ohne Ortsmitglieder', (pg.locator('.unplaced').count() == 0 and mobile) or 'Neuling' not in pg.inner_text('.unplaced'))
            # Bearbeiten: Mitglieder im Netz ändern (c2 heraus)
            pg.locator('.toolbar .loc-list-btn').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: „📍 Orte“ listet den Ort', pg.locator('.modal .loc-list li').count() == 1 and '5 Ch.' in pg.inner_text('.modal .loc-list'))
            pg.locator('.modal .loc-list button').click(); pg.wait_for_timeout(300)
            pg.locator('.modal .loc-edit').click(); pg.wait_for_timeout(300)
            pg.locator('.modal .loc-pick-btn').click(); pg.wait_for_timeout(700)
            check(f'Orte {tag}: Bearbeiten -> Netz mit den 5 vorgewählten Mitgliedern', pg.locator('.node.loc-pick').count() == 5 and 'Hafen 港' in pg.inner_text('.loc-bar'))
            pg.locator('button:has-text("Alles zeigen")').click(); pg.wait_for_timeout(200)
            tap_node('c2')
            pg.locator('.loc-bar .loc-next').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: Dialog „Ort bearbeiten“ mit 4 Charakteren, Speichern direkt', pg.locator('.modal h2').inner_text() == '📍 Ort bearbeiten'
                  and pg.locator('.modal .loc-members-list .tag').count() == 4 and pg.inner_text('.modal .loc-save') == 'Speichern')
            pg.locator('.modal input.loc-name').fill('Hafen Velmar'); pg.locator('.modal .loc-save').click(); pg.wait_for_timeout(600)
            ids = loc_ids(); lr = pg.evaluate('window.__db.locations[0]')
            check(f'Orte {tag}: Mitglied entfernt, Name geändert, Position behalten', ids['c2'] is None and ids['c1'] == L and lr['name'] == 'Hafen Velmar' and lr['map_x'] == locs[0]['map_x'])
            # Ein zweiter Ort übernimmt einen Charakter (höchstens ein Ort je Charakter)
            pg.locator('.toolbar .loc-btn').click(); pg.wait_for_timeout(300)
            tap_node('c1'); pg.locator('.loc-bar .loc-next').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: Hinweis „wechselt den Ort“', 'bisher Hafen Velmar' in pg.inner_text('.modal .loc-moved'))
            pg.locator('.modal input.loc-name').fill('Burg'); pg.locator('.modal .loc-save').click(); pg.wait_for_timeout(600)
            pg.locator('.banner.loc-place button:has-text("Abbrechen")').click(); pg.wait_for_timeout(400)
            check(f'Orte {tag}: Abbrechen beim Platzieren führt zurück zum Dialog (nichts gespeichert)', pg.locator('.modal h2').inner_text() == '📍 Neuer Ort'
                  and pg.locator('.modal input.loc-name').input_value() == 'Burg' and pg.evaluate('window.__db.locations.length') == 1)
            pg.locator('.modal .loc-save').click(); pg.wait_for_timeout(500)
            cv = pg.locator('.canvas').bounding_box()
            (pg.touchscreen.tap if mobile else pg.mouse.click)(cv['x'] + cv['width'] * 0.3, cv['y'] + cv['height'] * 0.4); pg.wait_for_timeout(700)
            l2 = [l['id'] for l in pg.evaluate('window.__db.locations') if l['name'] == 'Burg']
            check(f'Orte {tag}: zweiter Ort übernimmt den Charakter', len(l2) == 1 and loc_ids()['c1'] == l2[0] and pg.locator('.loc-pin').count() == 2)
            if not mobile:
                pg.goto(U + f'#/b/{BID}/tabelle'); pg.wait_for_timeout(400)
                pg.fill('input[type=search]', 'Hafen Velmar'); pg.wait_for_timeout(150)
                check('Orte Desktop: Tabelle sucht nach Ort und zeigt ihn als Standort', pg.locator('tbody tr').count() == 3 and '📍 Hafen Velmar' in pg.inner_text('tbody'))
                pg.fill('input[type=search]', '')
                # Export / Import
                pg.goto(U + '#/'); pg.wait_for_timeout(600)
                with pg.expect_download() as dl:
                    pg.locator('.board-card:has(h3:text-is("Testprojekt")) button:has-text("Exportieren")').click()
                data = json.loads(open(dl.value.path(), encoding='utf-8').read())
                ex = {l['name']: l for l in data.get('locations', [])}
                c4 = next(c for c in data['characters'] if c['id'] == 'c4')
                check('Orte: Export enthält Orte (Name, Position) und Zuordnung', set(ex) == {'Hafen Velmar', 'Burg'} and ex['Hafen Velmar']['mapPos']['x'] == locs[0]['map_x']
                      and c4['location'] == ex['Hafen Velmar']['id'])
                doc = {'format': 'charakter-netz', 'version': 2, 'name': 'Import mit Orten', 'factions': [], 'links': [],
                       'locations': [{'id': 'L1', 'name': '  Markt  ', 'mapPos': {'x': 0.2, 'y': 0.3}}, {'id': 'L2', 'name': 'z' * 90, 'mapPos': {'x': 5, 'y': -1}},
                                     {'id': 'L3', 'name': '   '}, {'id': 'L4', 'name': 'Ohne Position'}],
                       'characters': [{'id': 'a', 'name': 'A', 'x': 0, 'y': 0, 'location': 'L1'}, {'id': 'b', 'name': 'B', 'x': 90, 'y': 0, 'location': 'L1'},
                                      {'id': 'c', 'name': 'C', 'x': 180, 'y': 0, 'location': 'L3'}, {'id': 'd', 'name': 'D', 'x': 270, 'y': 0, 'location': 'gibtsnicht'}]}
                pg.set_input_files('input[type=file][accept*="json"]', {'name': 'o.json', 'mimeType': 'application/json', 'buffer': json.dumps(doc).encode()}); pg.wait_for_timeout(1500)
                r = pg.evaluate("""(() => { const d = window.__db; const b = d.boards.find(b => b.name === 'Import mit Orten'); if (!b) return null;
                    const ls = d.locations.filter(l => l.board_id === b.id); const name = (id) => (ls.find(l => l.id === id) || {}).name || null;
                    return { ls: ls.map(l => [l.name.length, l.map_x, l.map_y]), names: ls.map(l => l.name), ch: Object.fromEntries(d.characters.filter(c => c.board_id === b.id).map(c => [c.name, name(c.location_id)])) }; })()""")
                check('Orte: Import übernimmt Orte und Zuordnung, prüft Name/Position, ungültige Bezüge -> ohne Ort',
                      r and r['names'][0] == 'Markt' and [x[0] for x in r['ls']] == [5, 60, 13] and r['ls'][1][1:] == [1, 0] and r['ls'][2][1:] == [None, None]
                      and r['ch'] == {'A': 'Markt', 'B': 'Markt', 'C': None, 'D': None}, r)
                pg.goto(U + f'#/b/{BID}/karte'); pg.wait_for_timeout(600)
            # Löschen: Charaktere bleiben und erscheinen wieder einzeln
            pg.locator('.toolbar .loc-list-btn').click(); pg.wait_for_timeout(300)
            pg.locator('.modal .loc-list button:has-text("Hafen Velmar")').click(); pg.wait_for_timeout(300)
            pg.locator('.modal .loc-del').click(); pg.wait_for_timeout(300)
            pg.locator('.modal button:has-text("Löschen")').last.click(); pg.wait_for_timeout(600)
            ids = loc_ids()
            check(f'Orte {tag}: Ort gelöscht, Charaktere bleiben (ohne Ort) und erscheinen wieder einzeln', len(pg.evaluate("window.__db.locations.filter(l => l.board_id === '%s')" % BID)) == 1
                  and ids['c4'] is None and ids['c5'] is None and pg.locator('.pin[data-char="c4"]').count() == 1 and pg.locator('.loc-pin').count() == 1)
            # Besucher (nur ansehen): sieht Orte, kann sie nicht bearbeiten
            pg.evaluate(f"""(() => {{ const d = window.__db; d.board_visits.push({{ user_id: 'u-owner', board_id: '{BID2}', visited_at: '2026-11-22T10:00:00Z', can_edit: false }});
                const b = d.boards.find(b => b.id === '{BID2}'); b.map_path = '{BID2}/map-1.jpg'; b.map_w = 600; b.map_h = 400;
                d.locations.push({{ id: 'lv', board_id: '{BID2}', name: '京都', map_x: 0.5, map_y: 0.5 }});
                for (const [i, n] of ['太郎', '花子'].entries()) d.characters.push({{ id: 'v' + i, board_id: '{BID2}', name: n, short: '', info: '', place: '', image_path: null, x: i * 200, y: 0, map_x: 0.1, map_y: 0.1, dead: false, location_id: 'lv' }}); }})()""")
            pg.goto(U + '#/'); pg.wait_for_timeout(500); pg.goto(U + f'#/b/{BID2}/netz'); pg.wait_for_timeout(800)
            check(f'Orte {tag}: Besucher ohne „📍 Neuer Ort“, aber Ort in der Legende', pg.locator('.loc-btn').count() == 0 and pg.locator('.legend .legend-loc').count() == 1)
            pg.goto(U + f'#/b/{BID2}/karte'); pg.wait_for_timeout(700)
            check(f'Orte {tag}: Besucher sieht den Ort als einen Punkt (2)', pg.locator('.loc-pin').count() == 1 and pg.inner_text('.loc-pin .loc-num') == '2' and pg.locator('.pin:not(.loc-pin)').count() == 0)
            pg.locator('.toolbar .loc-list-btn').click(); pg.wait_for_timeout(300)
            pg.locator('.modal .loc-list button').click(); pg.wait_for_timeout(300)
            check(f'Orte {tag}: Besucher: Ort ohne Bearbeiten/Löschen', pg.locator('.modal h2').inner_text() == 'Ort' and pg.locator('.modal .loc-edit').count() == 0
                  and pg.locator('.modal .loc-del').count() == 0 and pg.locator('.modal .loc-focus').count() == 1)
            ctx.close()

        section('Grundfunktionen', basics)
        section('Japanisch', japanese)
        section('Einladung', invite)
        section('Teilen Desktop', sharing, False)
        section('Teilen Handy', sharing, True)
        section('Handy-Ansichten', mobile_views)
        section('Verstorbene + Auswahl', selection)
        section('Übersicht', overview)
        section('Ersteller übertragen Desktop', transfer_owner, False)
        section('Ersteller übertragen Handy', transfer_owner, True)
        section('Fraktions-Vorschläge Desktop', faction_suggest, False)
        section('Fraktions-Vorschläge Handy', faction_suggest, True)
        section('Titelbild', cover)
        section('Dialog sperrt Hintergrund Desktop', modal_lock, False)
        section('Dialog sperrt Hintergrund Handy', modal_lock, True)
        section('Handy-Größen', mobile_size)
        section('Bearbeitungsrechte Desktop', rights, False)
        section('Bearbeitungsrechte Handy', rights, True)
        section('Notizzettel Desktop', notes, False)
        section('Notizzettel Handy', notes, True)
        section('Orte Desktop', places, False)
        section('Orte Handy', places, True)
        section('Updates', updates)
        b.close()
    srv.shutdown()
    check('Keine JavaScript-Fehler in der Seite', not errs, errs[:3])
    print(f'\nOberfläche: {sum(results)} von {len(results)} Prüfungen bestanden. Screenshots: {OUT}')
    sys.exit(0 if all(results) else 1)


if __name__ == '__main__':
    main()
