"""Static, public reconciliation examples. Never load a local queue or an account export."""
import csv
from html import escape as esc
from io import StringIO
from pathlib import Path
import re

GUIDES = {
    "ledger": {
        "article": "https://sipixlab.blogspot.com/2026/12/blog-post.html",
        "headline": "How to Reconcile Two CSV Ledgers in n8n When the Totals Match",
        "slug": "csv-ledger-reconciliation", "title": "Plan vs. actual",
        "seo": "Compare planned and actual CSV ledgers with n8n",
        "description": "Match records by ID and find differences that cancel out in the total. Check missing entries, changes in currency and repeated IDs.",
        "unit": "records", "input": [("plan", "Planned amounts"), ("actual", "Actual postings")],
        "cols": [("record_id","Record"),("planned","Planned"),("actual","Actual"),("actual_minus_plan","Difference")],
        "focus": "Two errors. One balanced total.",
        "values": [("R-101","100.00 → 135.00","+35.00"),("R-102","200.00 → 165.00","−35.00")],
        "explain": "These two records total USD 300.00 in each file. A check of the sum alone would miss both changes.",
        "rule": "Subtract planned from actual only when an ID occurs once on each side in the same currency. The calculation uses integer hundredths. A blank difference means the comparison needs investigation.",
        "steps": ["Use a stable, case-sensitive record_id in both exports. List a currency code and a signed amount for every record.",
                  "Choose Single period for these files. Upload plan.csv and actual.csv in the matching fields, leave the optional fields blank and submit. For Monthly mode, use the sample files from the SiPix Lab article below.",
                  "Filter review to YES. Check R-104 and R-105 for missing entries, R-106 for a currency change and R-107 for a repeated ID before investigating differences."],
        "faq": ("Why is the amount missing for R-107?", "The plan contains two rows with that ID. The report points to both source records and leaves the ambiguous amount blank. Resolve the duplicate before comparing again."),
    },
    "invoice": {
        "article": "https://sipixlab.blogspot.com/2026/12/n8n-duplicate-invoice-check.html",
        "headline": "How to Find Duplicate Invoices in n8n Without Mixing Up Suppliers",
        "slug": "duplicate-invoice-detector", "title": "Duplicate invoices",
        "seo": "Detect duplicate supplier invoices in a CSV with n8n",
        "description": "Find repeated invoice numbers, formatting changes and conflicting totals. Keep unrelated suppliers separate and inspect possible duplicates.",
        "unit": "invoices", "input": [("invoices","Supplier invoices")],
        "cols": [("supplier_id","Supplier"),("invoice_no","Invoice"),("invoice_date","Date"),("amount","Amount")],
        "focus": "Same invoice, different spelling.",
        "values": [("SUP-C","AP/017","€85.50"),("SUP-C","ap 017","€85.50")],
        "explain": "The reference, date and amount match after normalization. Review both records before deciding whether a payment was duplicated.",
        "rule": "Compare invoice numbers within each supplier after removing spaces, hyphens and slashes and ignoring case. Preserve leading zeros. A changed amount, date or currency on the same number is a conflict.",
        "steps": ["Prepare supplier_id, invoice_no, invoice_date, currency and amount. Use real dates in YYYY-MM-DD format and positive invoice amounts.",
                  "Attach invoices.csv to the Invoices CSV field. Choose Check and download CSV. Import the report with invoice_no set to text to keep leading zeros.",
                  "Inspect number_group and same_total_group. SUP-A repeats exactly, SUP-C changes format, SUP-D has conflicting amounts and SUP-E has two numbers with the same date and total."],
        "faq": ("Do eight flagged rows mean eight duplicate payments?", "No. The example contains four pairs for review. Two separate purchases can share a date and total. Compare the original invoices before acting."),
    },
    "payout": {
        "article": "https://sipixlab.blogspot.com/2026/12/n8n-payout-reconciliation.html",
        "headline": "How to Reconcile Payouts in n8n and Trace a Two-Cent Bank Difference",
        "slug": "payment-reconciliation", "title": "Payment reconciliation",
        "seo": "Reconcile payment fees and refunds with bank deposits in n8n",
        "description": "Compare charges less refunds and fees with bank deposits. Spot short payouts, repeated events and missing deposits without mixing currencies.",
        "unit": "payout groups", "input": [("events","Processor events"), ("deposits","Bank deposits")],
        "cols": [("payout_id","Payout"),("expected_net","Expected"),("deposited","Deposited"),("bank_minus_net","Difference")],
        "focus": "A two-cent shortfall.",
        "values": [("B-42","Expected net","$97.01"),("B-42","Bank deposit","$96.99")],
        "explain": "A USD 100.00 charge less a 2.99 fee should settle at 97.01. The bank paid 96.99, so the reported difference is −0.02.",
        "rule": "Group by payout_id and currency. Expected net equals charges less refunds and fees. Subtract expected net from the signed bank deposit. Never count a repeated event ID twice.",
        "steps": ["Record charge, refund and fee events as positive amounts. Give each event a unique event_id. Use a signed amount for the bank deposit.",
                  "Attach events.csv to Events CSV and deposits.csv to Deposits CSV. Choose Check and download CSV. Supply one deposit per payout and currency.",
                  "Compare B-41 in USD and EUR separately. Investigate the repeated EV-08 across two batches and the two deposits for B-47 before relying on the total."],
        "faq": ("Why is the net blank for B-45 and B-46?", "Both batches contain EV-08. The report flags each affected group because it cannot tell which batch owns the payment. Correct the export and rerun it."),
    },
}

# Set only after manually verifying a public listing. Never use a Creator Hub edit URL.
PUBLIC_LISTINGS = {
    "ledger": "https://n8n.io/workflows/24937-compare-planned-and-actual-csv-ledgers-and-flag-record-variances/",
}
FILES = ("plan.csv", "actual.csv", "invoices.csv", "events.csv", "deposits.csv",
         "ledger-review.csv", "invoice-review.csv", "payout-review.csv", "automation.css", "review.js")


def template_url(k):
    url = PUBLIC_LISTINGS.get(k)
    if url and not re.fullmatch(r"https://n8n\.io/workflows/[0-9]+-[a-z0-9-]+/?", url):
        raise ValueError("Invalid public n8n workflow URL")
    return url


def listing(k, *, card=False):
    url = template_url(k)
    if not url:
        return '' if card else '<p class="notice">The sample files and report are available here. A public n8n template link is not available yet.</p>'
    label = "Open the free ledger template on n8n" if k == "ledger" else "Open template on n8n"
    link = f'<a class="primary" href="{esc(url)}">{label} ↗</a>'
    return link if card else f'<p>{link}</p>'


def layout(title, description, url, metadata, body, home=False):
    p = "../" if home else "../../"
    h = "./" if home else "../"
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | AI Micro Utilities</title>
<meta name="description" content="{esc(description)}">
{metadata(title,description,url)}
<link rel="stylesheet" href="{p}assets/automation/automation.css">
<script src="{p}assets/common.js" defer></script>
<script src="{p}assets/automation/review.js" defer></script>
</head><body>
<a class="skip" href="#content">Skip to content</a>
<header><nav class="wrap" aria-label="Site"><a class="brand" href="{h}"><svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="9" fill="#12584d"/><path d="M8 10h16M8 16h6M8 22h5M17 20l3 3 5-7" fill="none" stroke="#c6f6d9" stroke-width="2.4" stroke-linecap="round"/></svg>AI Micro Utilities</a>
<a class="back" href="{p}">All tools <span lang="ko">한국어</span> ↗</a></nav></header>
<main class="wrap" id="content">{body}</main>
<footer><div class="wrap"><p>Independent examples for n8n. All records are fictional.</p><nav aria-label="More"><a href="{p}privacy" hreflang="ko">Privacy (KO)</a><a href="{p}about" hreflang="ko">About (KO)</a></nav></div></footer>
</body></html>
"""


def example(g, key=None):
    rows = "".join(f'<div class="pair"><code>{key}</code><span>{label}</span><strong>{value}</strong></div>' for key,label,value in g["values"])
    trial = ''
    if key:
        label, value = {
            'ledger': ('Try another actual for R-101 (USD)', '135.00'),
            'invoice': ('Try another SUP-C reference', 'ap 017'),
            'payout': ('Try another B-42 deposit (USD)', '96.99'),
        }[key]
        mode = 'text' if key == 'invoice' else 'decimal'
        trial = f"""<div class="try" data-trial="{key}" hidden>
<label for="trial">{label}</label>
<div><input id="trial" type="text" maxlength="64" inputmode="{mode}" autocomplete="off" value="{value}"><button type="button">Reset</button></div>
<output for="trial" aria-live="polite"></output><small>Local example only. Downloads stay unchanged.</small></div>"""
    return f'<aside><div class="eyebrow"><i></i> Worked example</div><h2>{g["focus"]}</h2>{rows}<p>{g["explain"]}</p>{trial}</aside>'


def article_link(g):
    return (f'<a class="tutorial" href="{esc(g["article"])}" hreflang="en">'
            f'{esc(g["headline"])} <span aria-hidden="true">↗</span></a>')


def cards(except_key=None):
    prefix="../" if except_key else ""
    return '<div class="cards">' + "".join(
        f'<article class="card"><div class="mark"><span>0{n}</span>SiPix Lab · Guide</div>'
        f'<h3>{article_link(g)}</h3><p>{g["description"]}</p>'
        f'<a class="practice" href="{prefix}{g["slug"]}/">Try the CSV example <span aria-hidden="true">→</span>'
        f'<span class="sr-only"> for {g["title"]}</span></a>'
        f'{listing(k, card=True) if not except_key else ""}</article>'
        for n,(k,g) in enumerate(GUIDES.items(),1) if k!=except_key)+'</div>'


def index(url, metadata):
    title="Three n8n guides to CSV reconciliation"
    desc="Read three step-by-step n8n guides to comparing ledgers, finding duplicate invoices and checking payouts. Try each check with sample CSVs and review reports."
    body=f"""<section class="hero"><div><div class="eyebrow">Automation library / Finance</div>
<h1>CSV reconciliation <em>for n8n</em></h1><p>See what a totals check misses. Read a step-by-step guide on SiPix Lab or try the matching check here with fictional records.</p>
<a class="primary" href="#workflows">Browse all three guides ↓</a></div>{example(GUIDES['ledger'])}</section>
<section id="workflows"><h2>What do you need to check?</h2>{cards()}</section>
<section class="hint"><h2>Which files should I use?</h2><p>Follow each article with its own sample data. The interactive examples here use separate records and column names. Download the inputs and report together to compare them. No sign-in or upload is needed.</p></section>"""
    return layout(title,desc,url,metadata,body,True)


def guide(k,g,files,url,metadata):
    report=k+'-review.csv'
    data=list(csv.DictReader(StringIO(files[report].decode('utf-8-sig')), strict=True))
    if not data or any(r['review'] not in ('YES','NO') for r in data):
        raise ValueError('Invalid report '+report)
    n=sum(r['review']=='YES' for r in data)
    cols=g["cols"]
    header=''.join('<th scope="col">'+s+'</th>' for _,s in cols)
    lines=[]
    for r in data:
        flag=r['review']=='YES'
        fields=''.join('<td>'+esc(r[key] or '—')+'</td>' for key,_ in cols)
        currency=r.get('currency') or ' / '.join(dict.fromkeys(c for c in [r.get('plan_currency'),r.get('actual_currency')] if c))
        lines.append(f'<tr data-flag="{int(flag)}">{fields}<td>{esc(currency or "—")}</td><td><span class="pill">{esc(r["status"].replace("_"," ").capitalize())}</span></td></tr>')
    links=''.join(f'<a class="file" href="../../assets/automation/{stem}.csv" download><span>{label}<small>{stem}.csv</small></span><b>↓ CSV</b></a>' for stem,label in g['input'])
    steps=''.join(f'<li>{step}</li>' for step in g['steps'])
    body=f"""<a class="crumb" href="../">← All workflows</a>
<section class="hero detail"><div><div class="eyebrow">n8n / Reconciliation</div><h1>{g['title']}</h1><p>{g['description']}</p>
<a class="primary" href="#report">Inspect {n} flagged rows ↓</a></div>{example(g,k)}</section>
<section class="files"><div><h2>Sample inputs</h2><p>Download the fictional source files. This page never asks for your own records.</p></div><div>{links}</div></section>
<section id="report"><div class="toolbar"><div><h2>Review report</h2><p>{n} of {len(data)} {g['unit']} flagged for review</p></div>
<a class="save" href="../../assets/automation/{report}" download>↓ Full report CSV</a></div>
<div class="sheet"><div class="controls" hidden><label><input type="checkbox" id="flags"> Flagged only</label><small role="status" id="count"></small></div>
<div class="scroll" tabindex="0" role="region" aria-label="Scrollable report">
<table aria-label="{g['title']} report"><thead><tr>{header}<th scope="col">Currency</th><th scope="col">Status</th></tr></thead><tbody>{''.join(lines)}</tbody></table></div></div>
<p class="caption">Generated with n8n 2.50.6. A dash indicates an unavailable value. The full download includes all rows and source references.</p></section>
<section class="method"><div><h2>How the check works</h2><p>{g['rule']}</p><h3>{g['faq'][0]}</h3><p>{g['faq'][1]}</p></div>
<div><h2>Run in n8n</h2><p>Use a private instance with restricted form access. Files reach your n8n host. Check retention settings before processing real data.</p>
<ol>{steps}</ol><p>Use comma-separated UTF-8 files up to 1 MiB and 5,000 records each. Use at most two decimal places. No external credentials are required.</p>{listing(k)}</div></section>
<section class="hint"><h2>Step-by-step guide on SiPix Lab</h2><p>{article_link(g)}</p>
<p>Use the article’s own sample data when following the guide. The files on this page belong to the interactive example.</p></section>
<section><h2>Other workflows</h2>{cards(k)}</section>"""
    return layout(g['seo'],g['description'],url,metadata,body)


def write_automation(root, destination, base, metadata):
    source=root/'assets'/'automation'
    files={}
    target=destination/'assets'/'automation'
    target.mkdir()
    for name in FILES:
        path=source/name
        if source.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError('Missing or unsafe automation asset '+name)
        files[name]=path.read_bytes()
        (target/name).write_bytes(files[name])
    folder=destination/'automation'
    folder.mkdir()
    urls=[base+'automation/']
    (folder/'index.html').write_text(index(urls[0],metadata),encoding='utf8')
    for k,g in GUIDES.items():
        sub=folder/g['slug']
        sub.mkdir()
        urls.append(urls[0]+g['slug']+'/')
        (sub/'index.html').write_text(guide(k,g,files,urls[-1],metadata),encoding='utf8')
    return urls
