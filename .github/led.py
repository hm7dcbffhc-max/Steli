# Каталог стрічок і блоків живлення з 5watt.ua -> led.json (раз на день, повільно, лише відкриті розділи)
import datetime
import html
import json
import re
import sys
import time
import urllib.request

BASE = 'https://5watt.ua/uk/'
CATS = [('s', 24, 'svitlodiodna-strichka-24v-189'), ('s', 12, 'svitlodiodna-strichka-12v-188'),
        ('p', 24, 'bloky-zhyvlennya-24v-204'), ('p', 12, 'bloky-zhyvlennya-12v-203')]
DV = 2  # версія розбору сторінки товару; збільшити, щоб перечитати всі
BRANDS = ['COLORS', 'Mi-Light', 'Rishang', 'B-LED', 'BIOM', 'OEM', 'Mean Well', 'Kanlux', 'LEDVANCE', 'JLFK', 'E.NEXT', 'JINBO']


def get(url):
    for n in range(3):
        try:
            q = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; SteliPrice/1.0)', 'Accept-Language': 'uk'})
            with urllib.request.urlopen(q, timeout=40) as r:
                s = r.read().decode('utf-8', 'replace')
            time.sleep(1)
            return s
        except Exception as e:
            err = e
            time.sleep(5 * (n + 1))
    raise err


num = lambda s: float(re.sub(r'[\s\xa0]', '', s).replace(',', '.'))
text = lambda s: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()


def cards(s):
    for b in re.split(r'<div class="product-layout ', s)[1:]:
        a = re.search(r'data-pid="(\d+)"', b)
        m = re.search(r'<a href="([^"]+)" title="([^"]+)"', b)
        p = re.search(r'class="sc-module-price [^"]*">\s*([\d\s\xa0.,]+?)\s*грн', b)
        if a and m and p:
            st = re.search(r'Відправимо сьогодні|Є в наявності|Товар закінчується', b)
            yield a[1], html.unescape(m[1]), text(m[2]), num(p[1]), 1 if st else 0


def attrs(s):
    out = {}
    for row in re.split(r'<div class="fivewatt-attribute-row"[^>]*>', s)[1:]:
        n = re.search(r'fivewatt-attribute-name">(.*?)</div>', row, re.S)
        v = re.search(r'fivewatt-attribute-(?:selection|value)[^>]*>(.*?)</div>', row, re.S)
        if n and v:
            out[text(n[1])] = text(v[1])
    return out


def watts(t, top=5000):
    t = re.sub(r'(\d+(?:[.,]\d+)?)\s*\+\s*(\d+(?:[.,]\d+)?)\s*W', lambda m: '%gW' % (num(m[1]) + num(m[2])), t)
    L = [float(x.replace(',', '.')) for x in re.findall(r'(?<![-\d.,])(\d+(?:[.,]\d+)?)\s*(?:W|Вт)(?![\w])', t)]
    return next((x for x in L if 2 <= x <= top), 0)


def light(t):
    """w тепле, n нейтральне, c холодне, m змінне біле, r кольорове, o один колір"""
    u = t.upper()
    if 'RGB' in u or 'SPI' in u:
        return 'r'
    if re.search(r'CCT|ССТ|DUAL WHITE', u) or re.search(r'\d{4}\s*-\s*\d{4}\s*[KК]', u):
        return 'm'
    k = re.search(r'(?<!\d)(\d{4,5})\s*[KК](?!\w)', u)
    if k:
        k = int(k[1])
        return 'w' if k < 3700 else 'n' if k < 5100 else 'c'
    if re.search(r'-WW\b|\bWW\b|ТЕПЛ', u):
        return 'w'
    if re.search(r'-NW\b|\bNW\b|НЕЙТРАЛЬН', u):
        return 'n'
    if re.search(r'-[CС]W\b|\b[CС]W\b|ХОЛОДН|\bБІЛ|\bБЕЛ|\sW\s', u):
        return 'c'
    if re.search(r'ЧЕРВОН|СИН|ЗЕЛЕН|ЖОВТ|РОЖЕВ|ФІОЛЕТ|-[RGBY]-', u):
        return 'o'
    return ''


def main(prev, dst):
    try:
        old = {x['i']: x for x in json.load(open(prev, encoding='utf-8'))['items']}
    except Exception:
        old = {}
    items, details = {}, 0
    for kind, volt, cat in CATS:
        first = get(BASE + cat)
        pages = max([int(x) for x in re.findall(re.escape(cat) + r'\?page=(\d+)', first)] or [1])
        L = list(cards(first))
        for i in range(2, min(pages, 30) + 1):
            L += cards(get(BASE + cat + '?page=%d' % i))
        if len(L) < 20:
            raise SystemExit('Мало товарів у ' + cat + ': сайт змінився?')
        for pid, url, name, price, stock in L:
            if pid in items or not re.search(r'стрічк|срічк|лента|блок|HDR', name, re.I):
                continue
            o = old.get(pid, {})
            top = 45 if kind == 's' else 5000
            x = {'i': pid, 'k': kind, 'v': volt, 'n': name, 'p': price, 's': stock, 'u': url.replace(BASE, ''), 'd': DV if o.get('d') == DV else 0}
            x['b'] = next((b for b in BRANDS if b.lower().replace('-', '') in name.lower().replace('-', '')), 'Інші')
            for f in ('w', 'r', 'ip', 'l'):
                if o.get('d') == DV and f in o:
                    x[f] = o[f]
            if stock and not x['d'] and details < 500:
                details += 1
                s = get(url)
                a = attrs(s)
                w = next((v for n, v in a.items() if 'отужність' in n), '')
                x['w'] = watts(w + (' W' if re.fullmatch(r'[\d.,]+', w) else '')) or watts(name, top)
                r = re.search(r'Одиниця замовлення\s*(\d+(?:[.,]\d+)?)\s*м(?!\w)', text(re.sub(r'<script.*?</script>', '', s, flags=re.S)))
                if r and kind == 's':
                    x['r'] = num(r[1])
                ip = re.search(r'IP\s?-?(\d\d)', name) or next((m for v in a.values() for m in [re.search(r'IP\s?(\d\d)', v)] if m), None)
                x['ip'] = int(ip[1]) if ip else (0 if kind == 'p' else 65 if re.search(r'(?<!не)герметичн', name, re.I) else 20)
                x['l'] = light(name) or light(a.get('Температура світла', '')) or light(a.get('Колір світла', '') or a.get('Колір світіння', ''))
                x['d'] = DV
            if not x['d']:
                x['w'] = watts(name, top)
                ip = re.search(r'IP\s?-?(\d\d)', name)
                x['ip'] = int(ip[1]) if ip else (0 if kind == 'p' else 65 if re.search(r'(?<!не)герметичн', name, re.I) else 20)
                x['l'] = light(name)
            if kind == 'p':
                x.pop('l', None)
            items[pid] = x
    out = {'at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'src': BASE, 'items': list(items.values())}
    json.dump(out, open(dst, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(len(items), 'товарів, в наявності', sum(x['s'] for x in items.values()), 'сторінок товарів прочитано', details)


main(sys.argv[1], sys.argv[2])
