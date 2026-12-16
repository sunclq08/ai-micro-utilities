"""Smoke-test the built English library with Python Playwright and installed Chrome."""
import csv
import io
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'dist'
BASE = os.environ.get('SITE_BASE_URL','https://ai-micro-utilities.pages.dev').rstrip('/') + '/'
BLOG = 'https://sipixlab.blogspot.com/2026/12/'
LEDGER_URL = 'https://n8n.io/workflows/24937-compare-planned-and-actual-csv-ledgers-and-flag-record-variances/'
ARTICLES = {
    'csv-ledger-reconciliation': BLOG + 'blog-post.html',
    'duplicate-invoice-detector': BLOG + 'n8n-duplicate-invoice-check.html',
    'payment-reconciliation': BLOG + 'n8n-payout-reconciliation.html',
}
CASES = [
    ('csv-ledger-reconciliation', ['plan','actual','ledger-review'],8,6),
    ('duplicate-invoice-detector', ['invoices','invoice-review'],11,8),
    ('payment-reconciliation', ['events','deposits','payout-review'],9,6),
]


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def csv_rows(data):
    return list(csv.reader(io.StringIO(data.decode('utf-8-sig')),strict=True))


def verify(browser, origin, width):
    page = browser.new_page(viewport={'width':width,'height':880},accept_downloads=True)
    page.set_default_timeout(5500)
    errors = []
    page.on('pageerror',lambda error: errors.append(str(error)))
    page.on('response',lambda r:errors.append(str(r.status)+' '+r.url) if r.status>=400 else None)
    def inspect(path):
        assert page.url == origin+path, page.url
        assert page.locator('html').get_attribute('lang') == 'en'
        assert page.locator('link[rel=canonical]').get_attribute('href') == BASE+path
        assert page.locator('meta[property="og:url"]').get_attribute('content') == BASE+path
        assert page.locator('meta[name="description"]').get_attribute('content')
        assert page.locator('h1').count()==1
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),path
        assert not page.locator('a[href*="creators.n8n.io"],a[href*="?ref="]').count()
        if os.environ.get('QA_SHOTS'):
            page.screenshot(path=str(Path(os.environ['QA_SHOTS'])/(path.rstrip('/').split('/')[-1]+'-'+str(width)+'.png')))
    page.goto(origin)
    def check_listing(expected):
        links = page.locator('a[href^="https://n8n.io/workflows/"]')
        assert links.count() == int(expected), page.url
        if expected:
            assert links.is_visible() and links.get_attribute('href') == LEDGER_URL
    check_listing(True)
    assert page.locator('[data-tool-card]').count()>=4
    page.locator('[data-tool-search]').fill('R&D')
    assert page.locator('[data-tool-card]:visible').count() >= 1
    page.locator('a[href="automation/"]').click()
    inspect('automation/')
    check_listing(True)
    assert page.locator('a.tutorial:visible').count() == 3
    for slug,files,total,flagged in CASES:
        example = page.locator('a.practice[href="'+slug+'/"]')
        card = page.locator('article.card').filter(has=example)
        article = card.locator('h3 a.tutorial')
        assert article.get_attribute('href') == ARTICLES[slug]
        headline = article.inner_text()
        example.click()
        inspect('automation/'+slug+'/')
        check_listing(slug == 'csv-ledger-reconciliation')
        if slug == 'csv-ledger-reconciliation':
            assert 'Single period' in page.locator('.method').inner_text()
            assert not page.locator('.method .notice').count()
        detail_link = page.locator('.hint a.tutorial')
        assert detail_link.get_attribute('href') == ARTICLES[slug]
        assert detail_link.inner_text() == headline
        trial=page.locator('#trial')
        output=page.locator('output')
        initial,alt,expected={
            'csv-ledger-reconciliation':('+35.00','100.00','Match · 0.00 USD'),
            'duplicate-invoice-detector':('Format repeat','AP/017','Exact repeat'),
            'payment-reconciliation':('-0.02','97.01','Match · 0.00 USD')
        }[slug]
        assert initial in output.inner_text()
        trial.fill(alt)
        assert expected in output.inner_text()
        trial.fill('=unsafe')
        assert any(s in output.inner_text() for s in ['Start the reference','Use up to'])
        page.get_by_role('button',name='Reset').click()
        assert initial in output.inner_text()
        assert page.locator('tbody tr:visible').count()==total
        page.get_by_label('Flagged only').check()
        assert page.locator('tbody tr:visible').count()==flagged
        assert page.locator('#count').inner_text()==f'{flagged} of {total} rows'
        assert page.locator('tbody tr[data-flag="0"]:visible').count()==0
        for name in files:
            fn=name+'.csv'
            with page.expect_download() as dl:
                page.locator('a[download][href$="/'+fn+'"]').click()
            assert dl.value.suggested_filename==fn
            data=dl.value.path().read_bytes()
            assert data==(ROOT/'assets'/'automation'/fn).read_bytes()
            if name.endswith('-review'):
                rows=csv_rows(data)
                assert len(rows)==total+1
                assert sum(row[rows[0].index('review')]=='YES' for row in rows[1:])==flagged
        page.get_by_label('Flagged only').uncheck()
        assert page.locator('tbody tr:visible').count()==total
        assert page.locator('.card').count()==2
        page.locator('a.crumb').click()
    page.locator('.back').click()
    assert page.url==origin
    assert not errors,errors
    page.close()
    print('PASS',width,'px | hub, 4 EN pages, 8 downloads, 3 report filters, return link')


def main():
    assert __debug__, 'Run without -O'
    urls=[node.text for node in ET.parse(DIST/'sitemap.xml').iterfind('.//{*}loc')]
    assert urls==(DIST/'sitemap.txt').read_text(encoding='utf8').splitlines()
    assert len(urls)==len(set(urls))
    assert BASE+'automation/' in urls and all(BASE+'automation/'+s+'/' in urls for s,*_ in CASES)
    assert not list((DIST/'automation').rglob('*.json'))
    assert not list((DIST/'assets'/'automation').glob('*.zip'))
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(DIST)))
    worker=Thread(target=server.serve_forever,daemon=True)
    worker.start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for width in (1366,390,320):
                verify(browser,'http://127.0.0.1:'+str(server.server_port)+'/',width)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__=='__main__':
    main()
