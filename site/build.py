#!/usr/bin/env python3
"""The PrivOS website: plain HTML files, no JavaScript, nothing loaded from other sites. English at /, German at /de/.

    python3 -I site/build.py [build] [--out DIR] [--release DIR] [--base-url URL] [--copy-release] [--site-url URL]
                                     [--repo-url URL] [--gpg-fingerprint FPR] [--preview]
    python3 -I site/build.py check

build    writes the site into DIR (default site/public). The download table comes from the real SHA256SUMS of a release
         (--release DIR, default ../dist when that has one); without a release the page says that the first one is not out yet.
         The links point to --base-url (for example the "releases" page of a code host), or to download/ next to the pages;
         --copy-release puts the release files into DIR/download/ (they are big; a rebuild keeps them).
         --site-url is the address the site will have (it makes canonical links, a sitemap and link previews); --repo-url adds a link
         to the source code. Text that only the maintainer can write (a fill-in marker) stops the build, unless --preview is given.
check    builds the site twice into a temporary folder (without a release and with a made-up one) and checks the result: links,
         images, headings, no scripts and no inline styles, English and German in step, checksums, size, contrast.

Source: pages/*.html (the two start pages, with a few {{names}} and @/ for "the root of the site"), style.css, assets/, and the
documents of the repository (README.md, README.de.md, docs/*.md, LICENSE), which are converted by mdconv.py."""
import argparse
import hashlib
import html
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
import mdconv                                   # noqa: E402
from texts import DOCS, T                       # noqa: E402

LANGS = ('en', 'de')
MARK = '.privos-site'
FILL = re.compile(r'@@' + r'FILL-IN[^@\n]*@@')
IMG_RE = re.compile(r'^privos-(?P<v>[0-9A-Za-z][0-9A-Za-z._+-]*)-x86_64\.img\.zst$')
PUBLISHED = {'README.md': 'docs/manual.html', 'README.de.md': 'de/docs/manual.html', 'LICENSE': 'LICENSE.txt'}
DOC_KEY = {'README.md': 'manual', 'README.de.md': 'manual'}
for _key, _en, _de in DOCS:
    DOC_KEY[_en] = _key
    if _key != 'manual':
        PUBLISHED[_en] = 'docs/%s.html' % _key


class BuildError(Exception):
    pass


# ---------------------------------------------------------------- small helpers
def root_prefix(path):
    """'' for index.html, '../' for de/index.html: the way from a page back to the root of the site"""
    return '../' * path.count('/')


def url_for(from_path, to_path):
    """the link from one page to another, relative; a link to an index.html goes to its folder"""
    start = posixpath.dirname(from_path) or '.'
    rel = posixpath.relpath(to_path, start)
    if posixpath.basename(rel) == 'index.html':
        d = posixpath.dirname(rel)
        rel = (d + '/') if d else './'
    return rel


def fmt_size(n, lang):
    kb, mb, gb = T[lang]['sizes']
    dec = ',' if lang == 'de' else '.'
    if n >= 1e9:
        return ('%.2f %s' % (n / 1e9, gb)).replace('.', dec)
    if n >= 1e6:
        return '%d %s' % (round(n / 1e6), mb)
    return '%d %s' % (max(1, round(n / 1e3)), kb)


def esc(s):
    return html.escape(s, quote=True)


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def source_version():
    try:
        m = re.search(r'^VERSION_ID="([^"]+)"', read(os.path.join(ROOT, 'lfs', 'stage2', '20-config.sh')), re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def components():
    """how many programs, libraries and sets of files are in the image itself: the rows of docs/THIRD-PARTY.md without those that only build or test it"""
    rows = read(os.path.join(ROOT, 'docs', 'THIRD-PARTY.md')).partition('\n## What is in the image')[2].splitlines()
    n = sum(l.startswith('| ') and not l.startswith('| Component ') and 'build only' not in l and 'tests only' not in l for l in rows)
    if not n:
        raise BuildError('docs/THIRD-PARTY.md has no list of what is in the image')
    return n


# ---------------------------------------------------------------- the release
def document(src):
    """a document of the repository, without its pictures: those are for the page of the repository on a code host, the site shows them on its start page"""
    return re.sub(r'<!-- pictures -->\n.*?<!-- /pictures -->\n\n?', '', read(os.path.join(ROOT, src)), flags=re.S)


def read_release(folder, sizes=None):
    """-> None, or {'version', 'files': [{name, sha, size}], 'raw': (sha, name), 'sources': (count, bytes), 'signed': bool}
    The sizes are those of the files in `folder`; a file that is not there (a release on a code host: only SHA256SUMS is at hand)
    gets its size from `sizes`, a dict {file name: bytes} (the names of the code host are flat: sources/a.tar.xz is a.tar.xz)."""
    sums = os.path.join(folder, 'SHA256SUMS') if folder else None
    if not sums or not os.path.isfile(sums):
        return None
    entries = []
    for n, line in enumerate(read(sums).splitlines(), 1):
        if not line.strip():
            continue
        m = re.match(r'^([0-9a-f]{64}) [ *](\S.*)$', line)
        if not m:
            raise BuildError('%s:%d is not a line of sha256sum' % (sums, n))
        entries.append((m.group(1), m.group(2)))
    img = [(h, n) for h, n in entries if IMG_RE.match(n)]
    if len(img) != 1:
        raise BuildError('%s: expected exactly one privos-VERSION-x86_64.img.zst, found %d' % (sums, len(img)))
    version = IMG_RE.match(img[0][1]).group('v')
    raw = [(h, n) for h, n in entries if n == 'privos-%s-x86_64.img' % version]
    tree = [(h, n) for h, n in entries if n == 'privos-%s-build-tree.tar.zst' % version]
    src = [(h, n) for h, n in entries if n.startswith('sources/')]

    def size(name):
        p = os.path.join(folder, name)
        if os.path.isfile(p):
            return os.path.getsize(p)
        got = (sizes or {}).get(posixpath.basename(name))
        return got if isinstance(got, int) and got >= 0 else None

    iso = [(h, n) for h, n in entries if n == 'privos-%s-x86_64.iso' % version]                   # (a release may have one)
    files = [{'name': n, 'sha': h, 'size': size(n), 'what': what} for what, (h, n) in [('dl_iso', x) for x in iso] + [('dl_img', img[0])]]
    if tree:
        files.append({'name': tree[0][1], 'sha': tree[0][0], 'size': size(tree[0][1]), 'what': 'dl_tree'})
    total = 0 if any(size(n) is None for _, n in src) else sum(size(n) for _, n in src)         # one unknown size: no total
    return {'version': version, 'files': files, 'raw': raw[0] if raw else None, 'sources': (len(src), total) if src else None,
            'signed': os.path.isfile(os.path.join(folder, 'SHA256SUMS.asc')), 'folder': folder}


def download_html(rel, lang, base, sources_url=None):
    t = T[lang]
    if not rel:
        return '<div class="callout"><p><strong>%s</strong></p><p>%s</p></div>' % (t['dl_none_title'], t['dl_none'])
    ext = ' rel="noopener noreferrer"' if base.startswith(('http://', 'https://')) else ''

    def link(name, label=None):
        return '<a href="%s"%s>%s</a>' % (esc(base + name), ext, esc(label or name))

    rows = []
    for f in rel['files']:
        size = fmt_size(f['size'], lang) if f['size'] else '&ndash;'
        rows.append('<tr><td>%s<span class="what">%s</span></td><td class="num">%s</td><td><code class="hash">%s</code></td></tr>'
                    % (link(f['name']), t[f['what']], size, f['sha']))
    if rel['sources']:
        count, total = rel['sources']
        size = fmt_size(total, lang) if total else None
        if sources_url:                                  # a code host has no folders: the files are on the page of the release
            ref = '<a href="%s" rel="noopener noreferrer">%s</a>' % (esc(sources_url), esc(t['dl_sources_page']))
        else:
            ref = link('sources/', t['dl_sources_name'])
        rows.append('<tr><td>%s<span class="what">%s</span></td><td class="num">%s</td><td><span class="muted">SHA256SUMS</span></td></tr>'
                    % (ref, t['dl_sources'] % (count, size or '?'), size or '&ndash;'))
    rows.append('<tr><td>%s<span class="what">%s</span></td><td class="num"></td><td></td></tr>' % (link('SHA256SUMS'), t['dl_sums']))
    if rel['signed']:
        rows.append('<tr><td>%s<span class="what">%s</span></td><td class="num"></td><td></td></tr>' % (link('SHA256SUMS.asc'), t['dl_asc']))
    return ('<div class="tablewrap"><table class="files"><thead><tr><th>%s</th><th class="num">%s</th><th>%s</th></tr></thead><tbody>\n%s\n</tbody></table></div>\n<p>%s</p>'
            % (t['dl_file'], t['dl_size'], t['dl_sha'], '\n'.join(rows), t['dl_update']))


def verify_html(rel, lang, fpr):
    t = T[lang]
    if not rel:
        return ''
    out = ['<h3>%s</h3>' % t['verify_title']]
    if rel['signed']:
        out.append('<p>%s</p>' % t['verify_signed'])
        out.append('<pre class="cmd"><code>gpg --verify SHA256SUMS.asc SHA256SUMS</code></pre>')
        if fpr:
            out.append('<p>%s <code>%s</code>. %s</p>' % (t['verify_fpr'], esc(fpr), t['verify_signed_note']))
    else:
        out.append('<p>%s</p>' % t['verify_unsigned'])
    out.append('<p>%s</p>' % t['verify_intro'])
    out.append('<pre class="cmd"><code>sha256sum -c SHA256SUMS --ignore-missing</code></pre>')
    if rel['sources']:
        out.append('<p>%s</p>' % t['verify_sources'])
    if rel['raw']:
        out.append('<p>%s</p>' % t['verify_ok'])
        out.append('<pre class="cmd"><code>zstd -d %s\nsha256sum %s</code></pre>' % (esc(rel['raw'][1] + '.zst'), esc(rel['raw'][1])))
        out.append('<p><code class="hash">%s</code></p>' % rel['raw'][0])
    return '\n'.join(out)


# ---------------------------------------------------------------- the site
class Site:
    def __init__(self, out, release, base_url, copy_release, site_url, repo_url, fpr, preview, sizes=None, sources_url=None):
        self.out = os.path.abspath(out)
        self.rel = read_release(release, sizes) if release else None
        self.sources_url = sources_url
        self.release_dir = release
        self.version = (self.rel['version'] if self.rel else None) or source_version()
        if not self.version:
            raise BuildError('the version is unknown (lfs/stage2/20-config.sh is missing and there is no release)')
        self.base = (base_url.rstrip('/') + '/') if base_url else None
        self.copy_release = copy_release
        self.site_url = site_url.rstrip('/') + '/' if site_url else None
        self.repo_url = repo_url
        self.fpr = fpr
        self.preview = preview
        self.pages = []
        self.warnings = []

    # ---- helpers
    def abs_url(self, path):
        if posixpath.basename(path) == 'index.html':
            path = path[:-len('index.html')]
        return self.site_url + path

    def download_base(self, path):
        """the start of every download link, seen from the page `path`"""
        if self.base:
            return self.base
        return root_prefix(path) + 'download/'

    def macros(self, path, lang):
        rel = self.rel
        base = self.download_base(path)
        v = self.version
        repo = issues = ''
        if self.repo_url:
            repo = '<a href="%s" rel="noopener noreferrer">%s</a>' % (esc(self.repo_url), T[lang]['foot_source'])
            issues = T[lang]['faq_issues'] % esc(self.repo_url.rstrip('/') + '/issues')
        return {
            'version': esc(v),
            'components': str(components()),
            'iso_name': 'privos-%s-x86_64.iso' % v,
            'img_name': 'privos-%s-x86_64.img.zst' % v,
            'raw_name': 'privos-%s-x86_64.img' % v,
            'downloads': download_html(rel, lang, base, self.sources_url),
            'verify': verify_html(rel, lang, self.fpr),
            'repo_link': repo,
            'issues': issues,
        }

    def expand(self, fragment, path, lang, root=None):
        mac = self.macros(path, lang)

        def sub(m):
            if m.group(1) not in mac:
                raise BuildError('pages: unknown name {{%s}}' % m.group(1))
            return mac[m.group(1)]

        text = re.sub(r'\{\{(\w+)\}\}', sub, fragment)
        root = root_prefix(path) if root is None else root
        return re.sub(r'@/([^\s"\'<>)]*)', lambda m: (root or './') if m.group(1) == '' else root + m.group(1), text)

    def add(self, path, lang, title, desc, main, alt=None, kind='page', body_class=''):
        self.pages.append({'path': path, 'lang': lang, 'title': title, 'desc': desc, 'main': main, 'alt': alt, 'kind': kind, 'class': body_class})

    # ---- the pages
    def build_pages(self):
        for lang in LANGS:
            frag = read(os.path.join(HERE, 'pages', 'index.%s.html' % lang))
            path = 'index.html' if lang == 'en' else 'de/index.html'
            main = self.expand(frag, path, lang)
            t = T[lang]
            self.add(path, lang, t['home_title'], t['home_desc'], main, alt='de/index.html' if lang == 'en' else 'index.html', kind='home', body_class='home')
        self.docs_pages()
        self.add('404.html', 'en', T['en']['e404_title'] + ' · PrivOS', T['en']['e404_title'],
                 '<section class="wrap narrow"><h1>%s</h1><p>%s</p><p><a class="btn primary" href="@/">%s</a></p></section>'
                 % (T['en']['e404_title'], T['en']['e404_text'], T['en']['e404_home']), kind='404')

    def doc_link(self, src, page_path, lang):
        def link(href, text):
            if re.match(r'^(https?:|mailto:)', href):
                return href
            frag = ''
            if '#' in href:
                href, frag = href.split('#', 1)
                frag = '#' + frag
            if not href:
                return frag
            target = posixpath.normpath(posixpath.join(posixpath.dirname(src), href))
            if target not in PUBLISHED:
                raise mdconv.MdError('%s links to %s, which is not on the site' % (src, href))
            url = url_for(page_path, PUBLISHED[target]) + frag
            key = DOC_KEY.get(target)
            if key and text.strip('`*') == href:                       # the text is only the file name: say what the document is
                tl = 'de' if target == 'README.de.md' else 'en' if target == 'README.md' else lang      # the manual is named in its own language
                label = T[tl]['doc_titles'][key][0]
                if lang == 'de' and key != 'manual':
                    label += ' (EN)'
                return url, label
            return url
        return link

    def docs_pages(self):
        for key, en_src, de_src in DOCS:
            for lang in LANGS:
                src = en_src if lang == 'en' or de_src is None else de_src
                if lang == 'de' and de_src is None:
                    continue                                       # the German site links to the English page
                path = ('docs/%s.html' if lang == 'en' else 'de/docs/%s.html') % key
                text = document(src)
                body, heads = mdconv.convert(text, self.doc_link(src, path, lang))
                bad = mdconv.lint(body)
                if bad:
                    raise BuildError('%s: %s' % (src, '; '.join(bad[:3])))
                short, h1, desc = T[lang]['doc_titles'][key]
                if key == 'manual':
                    body = re.sub(r'<h1 id="([^"]*)">.*?</h1>', lambda m: '<h1 id="%s">%s</h1>' % (m.group(1), esc(h1)), body, count=1, flags=re.S)
                elif '<h1' not in body:
                    body = '<h1>%s</h1>\n' % esc(h1) + body
                self.add(path, lang, '%s · PrivOS' % short, desc,
                         self.doc_main(body, heads, path, lang, key), alt=self.doc_alt(key, lang), kind='doc')
        for lang in LANGS:
            path = 'docs/index.html' if lang == 'en' else 'de/docs/index.html'
            self.add(path, lang, '%s · PrivOS' % T[lang]['docs_index_title'], T[lang]['docs_index_desc'], self.docs_index(path, lang),
                     alt='de/docs/index.html' if lang == 'en' else 'docs/index.html', kind='docs-index')

    def doc_alt(self, key, lang):
        de_has = [k for k, _, d in DOCS if d]
        if lang == 'en':
            return 'de/docs/%s.html' % key if key in de_has else 'de/docs/index.html'
        return 'docs/%s.html' % key

    def doc_main(self, body, heads, path, lang, key):
        t = T[lang]
        index = 'docs/index.html' if lang == 'en' else 'de/docs/index.html'
        toc = ''
        items = [(lv, i, x) for lv, i, x in heads if lv in (2, 3)]
        if len(items) >= 4:
            lis, open_sub = [], False
            for lv, i, x in items:
                if lv == 2:
                    if open_sub:
                        lis.append('</ul></li>')
                        open_sub = False
                    elif lis:
                        lis.append('</li>')
                    lis.append('<li><a href="#%s">%s</a>' % (i, esc(x)))
                else:
                    if not open_sub:
                        lis.append('<ul>')
                        open_sub = True
                    lis.append('<li><a href="#%s">%s</a></li>' % (i, esc(x)))
            if open_sub:
                lis.append('</ul>')
            lis.append('</li>')
            toc = '<nav class="toc" aria-label="%s"><p class="toc-title">%s</p><ul>%s</ul></nav>' % (t['toc_title'], t['toc_title'], '\n'.join(lis))
        return ('<div class="wrap doc%s"><p class="crumbs"><a href="%s">&larr; %s</a></p>%s<article class="prose">\n%s\n</article></div>'
                % ('' if toc else ' no-toc', url_for(path, index), t['docs_back'], toc, body))

    def docs_index(self, path, lang):
        t = T[lang]
        cards = []
        for key, en_src, de_src in DOCS:
            short, h1, desc = t['doc_titles'][key]
            target = ('docs/%s.html' if (lang == 'en' or de_src is None) else 'de/docs/%s.html') % key
            only = ''
            if lang == 'de' and de_src is None:
                only = ' <span class="tag">EN</span>'
            cards.append('<li><a class="card" href="%s"><span class="card-title">%s%s</span><span class="card-text">%s</span></a></li>'
                         % (url_for(path, target), esc(h1), only, esc(desc)))
        lic = t['doc_license']
        cards.append('<li><a class="card" href="%s"><span class="card-title">%s <span class="tag">EN</span></span><span class="card-text">%s</span></a></li>'
                     % (url_for(path, 'LICENSE.txt'), esc(lic[1]), esc(lic[2])))
        note = '<p class="muted">%s</p>' % t['docs_note'] if t['docs_note'] else ''
        return ('<div class="wrap narrow docs-index"><h1>%s</h1>%s<ul class="cards docs-list">\n%s\n</ul></div>' % (t['docs_index_title'], note, '\n'.join(cards)))

    # ---- the layout
    def render(self, page):
        path, lang = page['path'], page['lang']
        t = T[lang]
        root = root_prefix(path)
        if page['kind'] == '404':                         # shown for any address that is not there: only a path from the root works
            root = urlparse(self.site_url).path if self.site_url else '/'
        home = url_for(path, 'index.html' if lang == 'en' else 'de/index.html')
        docs = url_for(path, 'docs/index.html' if lang == 'en' else 'de/docs/index.html')
        nav = ''.join('<a href="%s#%s">%s</a>' % (home, i, esc(label)) if i != 'docs' else '<a href="%s">%s</a>' % (docs, esc(label)) for i, label in t['nav'])
        switch = ''
        if page['alt']:
            other = 'de' if lang == 'en' else 'en'
            switch = '<a class="lang" href="%s" hreflang="%s" lang="%s" title="%s">%s</a>' % (url_for(path, page['alt']), other, other, esc(t['switch_title']), esc(t['switch_label']))
        head = []
        if self.site_url:
            head.append('<link rel="canonical" href="%s">' % esc(self.abs_url(path)))
            if page['alt']:
                en_path = path if lang == 'en' else page['alt']
                de_path = page['alt'] if lang == 'en' else path
                head.append('<link rel="alternate" hreflang="en" href="%s">' % esc(self.abs_url(en_path)))
                head.append('<link rel="alternate" hreflang="de" href="%s">' % esc(self.abs_url(de_path)))
                head.append('<link rel="alternate" hreflang="x-default" href="%s">' % esc(self.abs_url(en_path)))
            for k, v in (('og:type', 'website'), ('og:site_name', 'PrivOS'), ('og:title', page['title']), ('og:description', page['desc']),
                         ('og:url', self.abs_url(path)), ('og:image', self.site_url + 'assets/og.png'), ('og:locale', 'de_DE' if lang == 'de' else 'en_US')):
                head.append('<meta property="%s" content="%s">' % (k, esc(v)))
            head.append('<meta name="twitter:card" content="summary_large_image">')
        repo = ''
        if self.repo_url:
            repo = ' · <a href="%s" rel="noopener noreferrer">%s</a>' % (esc(self.repo_url), t['foot_source'])
        main = page['main']
        if page['kind'] == '404':
            main = self.expand(main, path, lang, root)
        top = '<a class="to-top" href="#top">%s</a>' % t['foot_top'] if page['kind'] == 'home' else ''
        security = url_for(path, 'docs/security.html')
        return '''<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'self'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="dark">
<meta name="theme-color" content="#000000">
<title>{title}</title>
<meta name="description" content="{desc}">
{head}<link rel="icon" type="image/png" href="{root}assets/favicon.png">
<link rel="apple-touch-icon" href="{root}assets/apple-touch-icon.png">
<link rel="stylesheet" href="{root}assets/style.css">
</head>
<body class="{cls}" id="top">
<a class="skip" href="#main">{skip}</a>
<header class="top">
<div class="wrap bar">
<a class="brand" href="{home}"><img src="{root}assets/mark.png" width="32" height="32" alt=""><span>PrivOS</span></a>
<nav class="menu" aria-label="{menu}">{nav}</nav>
{switch}
</div>
</header>
<main id="main">
{main}
</main>
<footer class="foot">
<div class="wrap">
<p>PrivOS {version}. {lic}</p>
<p class="muted">{clean}</p>
<p class="links"><a href="{docs}">{fdocs}</a> · <a href="{security}">{fsec}</a> · <a href="{licfile}">{flic}</a>{repo} {top}</p>
</div>
</footer>
</body>
</html>
'''.format(lang=lang, title=esc(page['title']), desc=esc(page['desc']), head=''.join(h + '\n' for h in head), root=root, cls=page['class'],
           skip=esc(t['skip']), home=home, menu=esc(t['menu']), nav=nav, switch=switch, main=main,
           version=esc(self.version), lic=esc(t['foot_license']), clean=esc(t['foot_clean']), docs=docs, fdocs=esc(t['foot_docs']), security=security,
           fsec=esc(t['foot_security']), licfile=url_for(path, 'LICENSE.txt'), flic=esc(t['foot_licence_text']), repo=repo, top=top)

    # ---- output
    def write_all(self):
        out = self.out
        if os.path.exists(out) and os.listdir(out):
            if not os.path.exists(os.path.join(out, MARK)):
                raise BuildError('%s is not empty and was not made by this script (no %s inside): choose another --out' % (out, MARK))
            for name in os.listdir(out):
                if name in (MARK, 'download'):
                    continue
                p = os.path.join(out, name)
                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
        os.makedirs(out, exist_ok=True)
        write(os.path.join(out, MARK), 'This folder is made by site/build.py; it is emptied (except download/) when the site is built again.\n')
        for page in self.pages:
            text = self.render(page)
            m = FILL.search(text)
            if m:
                msg = '%s: still to be filled in by the maintainer: %s' % (page['path'], m.group(0)[2:70])
                if not self.preview:
                    raise BuildError(msg + ' (use --preview to build anyway)')
                self.warnings.append(msg)
            write(os.path.join(out, page['path']), text)
        shutil.copytree(os.path.join(HERE, 'assets'), os.path.join(out, 'assets'))
        shutil.copy2(os.path.join(HERE, 'style.css'), os.path.join(out, 'assets', 'style.css'))
        shutil.copy2(os.path.join(ROOT, 'LICENSE'), os.path.join(out, 'LICENSE.txt'))
        write(os.path.join(out, '.nojekyll'), '')
        robots = 'User-agent: *\nAllow: /\n'
        if self.site_url:
            robots += 'Sitemap: %ssitemap.xml\n' % self.site_url
            urls = ''.join('  <url><loc>%s</loc></url>\n' % esc(self.abs_url(p['path'])) for p in self.pages if p['kind'] != '404')
            write(os.path.join(out, 'sitemap.xml'), '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n%s</urlset>\n' % urls)
        write(os.path.join(out, 'robots.txt'), robots)
        if self.copy_release:
            self.copy_files()

    def copy_files(self):
        if not self.rel:
            raise BuildError('--copy-release needs a release (--release DIR with a SHA256SUMS)')
        dest = os.path.join(self.out, 'download')
        os.makedirs(dest, exist_ok=True)
        names = [f['name'] for f in self.rel['files']] + ['SHA256SUMS']
        if self.rel['signed']:
            names.append('SHA256SUMS.asc')
        for n in names:
            subprocess.run(['cp', '--reflink=auto', os.path.join(self.rel['folder'], n), os.path.join(dest, n)], check=True)
        src = os.path.join(self.rel['folder'], 'sources')
        if os.path.isdir(src):
            os.makedirs(os.path.join(dest, 'sources'), exist_ok=True)
            for n in sorted(os.listdir(src)):
                subprocess.run(['cp', '--reflink=auto', os.path.join(src, n), os.path.join(dest, 'sources', n)], check=True)

    def run(self):
        self.build_pages()
        self.write_all()


# ---------------------------------------------------------------- the check
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}


class PageScan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.problems = [], []
        self.ids, self.links, self.imgs, self.heads = set(), [], [], []
        self.title = ''
        self.has_desc = False
        self.lang = None
        self.sections, self.details, self.hashes = [], 0, []
        self._in_title = False
        self._in_hash = False
        self._head = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        line = self.getpos()[0]
        if tag not in VOID:
            self.stack.append((tag, line))
        if tag == 'html':
            self.lang = a.get('lang')
        if tag == 'title':
            self._in_title = True
        if tag == 'meta' and a.get('name') == 'description' and a.get('content'):
            self.has_desc = True
        if 'id' in a:
            if a['id'] in self.ids:
                self.problems.append('line %d: the id "%s" is there twice' % (line, a['id']))
            self.ids.add(a['id'])
        for k in a:
            if k == 'style' or k.startswith('on'):
                self.problems.append('line %d: <%s> has the attribute %s (no inline styles or scripts)' % (line, tag, k))
        if tag in ('script', 'iframe', 'object', 'embed', 'form', 'input', 'button', 'style', 'base'):
            self.problems.append('line %d: <%s> is not allowed on this site' % (line, tag))
        if tag == 'a' and 'href' in a:
            self.links.append(('a', a['href'], line))
            if a['href'].startswith(('http://', 'https://')) and 'noopener' not in (a.get('rel') or ''):
                self.problems.append('line %d: the external link %s has no rel="noopener noreferrer"' % (line, a['href']))
        if tag == 'link' and 'href' in a:
            if a.get('rel') in ('canonical', 'alternate'):
                pass
            else:
                self.links.append(('link', a['href'], line))
        if tag == 'img':
            self.imgs.append((a.get('src'), a.get('alt'), a.get('width'), a.get('height'), line))
            if a.get('src'):
                self.links.append(('img', a['src'], line))
            if a.get('alt') is None:
                self.problems.append('line %d: an <img> without alt' % line)
        if tag in ('h1', 'h2', 'h3', 'h4'):
            self._head = tag
            self.heads.append(tag)
        if tag == 'section' and a.get('id'):
            self.sections.append(a['id'])
        if tag == 'details':
            self.details += 1
        if tag == 'code' and 'hash' in (a.get('class') or '').split():
            self._in_hash = True

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if tag == 'title':
            self._in_title = False
        if tag == 'code':
            self._in_hash = False
        if not self.stack or self.stack[-1][0] != tag:
            self.problems.append('line %d: </%s> does not match %s' % (self.getpos()[0], tag, self.stack[-1] if self.stack else 'nothing'))
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    del self.stack[i:]
                    break
        else:
            self.stack.pop()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_hash and data.strip():
            self.hashes.append(data.strip())


def luminance(hexcolor):
    h = hexcolor.lstrip('#')
    r, g, b = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def check_tree(out, expect_hashes, problems, label):
    """look at a built site"""
    pages = {}
    for d, _, files in os.walk(out):
        for f in files:
            if f.endswith('.html'):
                pages[os.path.relpath(os.path.join(d, f), out).replace(os.sep, '/')] = os.path.join(d, f)
    if not pages:
        problems.append('%s: no pages' % label)
        return
    scans = {}
    for rel, p in sorted(pages.items()):
        text = read(p)
        s = PageScan()
        s.feed(text)
        s.close()
        scans[rel] = s
        for pr in s.problems:
            problems.append('%s %s: %s' % (label, rel, pr))
        for tag, line in s.stack:
            problems.append('%s %s: <%s> from line %d is never closed' % (label, rel, tag, line))
        if not s.lang:
            problems.append('%s %s: no lang on <html>' % (label, rel))
        if not s.title.strip():
            problems.append('%s %s: no title' % (label, rel))
        if not s.has_desc:
            problems.append('%s %s: no description' % (label, rel))
        if s.heads.count('h1') != 1:
            problems.append('%s %s: %d <h1> (there must be one)' % (label, rel, s.heads.count('h1')))
        if '\x00' in text:
            problems.append('%s %s: an unresolved placeholder' % (label, rel))
        if re.search(r'\{\{|\}\}|@/', text):
            problems.append('%s %s: an unexpanded {{name}} or @/' % (label, rel))
    # links and images
    for rel, s in scans.items():
        base = posixpath.dirname(rel)
        for kind, href, line in s.links:
            if re.match(r'^(https?:|mailto:)', href):
                if kind in ('img', 'link'):
                    problems.append('%s %s:%d: %s loads %s from another site' % (label, rel, line, kind, href))
                continue
            if (href.startswith('//') or href.startswith('/')) and rel == '404.html':
                continue                                          # the 404 page is shown at any depth: only paths from the root work there
            if href.startswith('//') or href.startswith('/'):
                problems.append('%s %s:%d: %s is an absolute path (the site must also work in a subfolder)' % (label, rel, line, href))
                continue
            path, _, frag = href.partition('#')
            if not path:
                target = rel
            else:
                target = posixpath.normpath(posixpath.join(base, path))
                if href.split('#')[0].endswith('/') or target in ('.', ''):
                    target = posixpath.normpath(posixpath.join(target, 'index.html'))
            if target.startswith('download') and 'download/' in target + '/' and not os.path.exists(os.path.join(out, target)):
                continue                                          # the release files are put there by the maintainer
            if not os.path.exists(os.path.join(out, target)):
                problems.append('%s %s:%d: the link %s leads nowhere (%s)' % (label, rel, line, href, target))
                continue
            if frag and target.endswith('.html'):
                ts = scans.get(target)
                if ts is not None and frag not in ts.ids:
                    problems.append('%s %s:%d: the link %s points to a place (#%s) that is not on the page' % (label, rel, line, href, frag))
    # English and German in step
    en, de = scans.get('index.html'), scans.get('de/index.html')
    if en and de:
        if en.sections != de.sections:
            problems.append('%s: the sections of the English and the German start page differ: %s / %s' % (label, en.sections, de.sections))
        if len(en.imgs) != len(de.imgs):
            problems.append('%s: %d pictures on the English start page, %d on the German one' % (label, len(en.imgs), len(de.imgs)))
        if en.details != de.details:
            problems.append('%s: %d questions in the English FAQ, %d in the German one' % (label, en.details, de.details))
        if en.heads != de.heads:
            problems.append('%s: the headings of the English and the German start page differ (%d / %d)' % (label, len(en.heads), len(de.heads)))
        for rel, s in (('index.html', en), ('de/index.html', de)):
            for src, alt, w, h, line in s.imgs:
                if not (alt or '').strip() and not src.endswith('assets/mark.png'):
                    problems.append('%s %s:%d: the picture %s has an empty alt' % (label, rel, line, src))
                if not (w and h):
                    problems.append('%s %s:%d: the picture %s has no width and height (the page would jump while loading)' % (label, rel, line, src))
    else:
        problems.append('%s: the start pages are missing' % label)
    # checksums on the page = SHA256SUMS
    shown = set()
    for s in scans.values():
        shown.update(h for h in s.hashes if re.fullmatch(r'[0-9a-f]{64}', h))
    if expect_hashes is not None and not expect_hashes <= shown:
        problems.append('%s: checksums of the release that are not on the page: %s' % (label, ', '.join(sorted(expect_hashes - shown))[:100]))
    if expect_hashes is not None and not shown <= expect_hashes:
        problems.append('%s: a checksum on the page is not in SHA256SUMS' % label)
    # weight
    total = 0
    for d, _, files in os.walk(out):
        for f in files:
            p = os.path.join(d, f)
            size = os.path.getsize(p)
            if 'download' in os.path.relpath(p, out).split(os.sep)[:1]:
                continue
            total += size
            if f.endswith(('.webp', '.png', '.jpg')) and size > 400 * 1024:
                problems.append('%s: %s is %d KB (a picture should stay under 400 KB)' % (label, os.path.relpath(p, out), size // 1024))
    if total > 4 * 1024 * 1024:
        problems.append('%s: the site is %.1f MB without the downloads (keep it under 4 MB)' % (label, total / 1048576.0))
    # the style sheet
    css = read(os.path.join(out, 'assets', 'style.css'))
    if re.search(r'@import|url\(\s*[\'"]?(https?:|//)', css):
        problems.append('%s: the style sheet loads something from another site' % label)
    colors = dict(re.findall(r'--([\w-]+):\s*(#[0-9a-fA-F]{6})\b', css))
    for fg, bg, need in (('text', 'bg', 4.5), ('muted', 'bg', 4.5), ('muted', 'panel', 4.5), ('text', 'panel', 4.5), ('link', 'bg', 4.5), ('link', 'panel', 4.5),
                         ('accent-ink', 'accent', 4.5), ('amber', 'bg', 4.5), ('danger', 'bg', 4.5)):
        if fg in colors and bg in colors:
            c = contrast(colors[fg], colors[bg])
            if c < need:
                problems.append('%s: the contrast of --%s on --%s is %.1f (at least %.1f is needed)' % (label, fg, bg, c, need))
        else:
            problems.append('%s: the colour --%s or --%s is not defined in style.css' % (label, fg, bg))
    for name in ('favicon.png', 'apple-touch-icon.png', 'mark.png', 'og.png'):
        if not os.path.isfile(os.path.join(out, 'assets', name)):
            problems.append('%s: assets/%s is missing' % (label, name))
    for f in ('robots.txt', 'LICENSE.txt', '404.html'):
        if not os.path.isfile(os.path.join(out, f)):
            problems.append('%s: %s is missing' % (label, f))


def cmd_check():
    problems = []
    tmp = tempfile.mkdtemp(prefix='privos-site-check-')
    try:
        # 1. no release
        out1 = os.path.join(tmp, 'a')
        Site(out1, None, None, False, None, None, None, preview=True).run()
        check_tree(out1, None, problems, 'no release:')
        # 2. a made-up release, with signature, sources and absolute addresses
        rel = os.path.join(tmp, 'rel')
        os.makedirs(os.path.join(rel, 'sources'))
        v = '9.9.9'
        names = ['privos-%s-x86_64.img.zst' % v, 'privos-%s-build-tree.tar.zst' % v, 'privos-%s-x86_64.iso' % v, 'sources/a.tar.xz', 'sources/b.tar.gz']
        lines = []
        hashes = set()                                         # the checksums that the page must show: image, build tree, ISO, the unpacked image
        for i, n in enumerate(names):
            with open(os.path.join(rel, n), 'wb') as f:
                f.write(b'x' * (1000 * (i + 1) * 1000))
            h = hashlib.sha256(b'file%d' % i).hexdigest()
            if i < 3:
                hashes.add(h)
            lines.append('%s  %s' % (h, n))
        raw = hashlib.sha256(b'raw').hexdigest()
        hashes.add(raw)
        lines.insert(0, '%s  privos-%s-x86_64.img' % (raw, v))
        write(os.path.join(rel, 'SHA256SUMS'), '\n'.join(lines) + '\n')
        write(os.path.join(rel, 'SHA256SUMS.asc'), 'signature\n')
        out2 = os.path.join(tmp, 'b')
        Site(out2, rel, 'https://example.org/releases/v%s' % v, False, 'https://example.org/privos/', 'https://example.org/privos/code', '0123 4567 89AB CDEF', preview=True).run()
        check_tree(out2, hashes, problems, 'release:')
        page = read(os.path.join(out2, 'index.html'))
        at = [page.find('"https://example.org/releases/v%s/privos-%s-x86_64.%s"' % (v, v, x)) for x in ('iso', 'img.zst')]
        if min(at) < 0:
            problems.append('release: the download links do not use --base-url')
        elif at[0] > at[1]:
            problems.append('release: the ISO is not the first file of the table')
        if 'zstd -d privos-%s-x86_64.img.zst' % v not in page:
            problems.append('release: the check after unpacking does not name the image')
        for need in ('rel="canonical"', 'hreflang="de"', 'og:image'):
            if need not in read(os.path.join(out2, 'index.html')):
                problems.append('release: --site-url did not make %s' % need)
        if not os.path.isfile(os.path.join(out2, 'sitemap.xml')):
            problems.append('release: no sitemap.xml')
        # 2b. the same release, copied next to the pages (the links are relative then, and the files must be there)
        out3 = os.path.join(tmp, 'd')
        Site(out3, rel, None, True, None, None, None, preview=True).run()
        check_tree(out3, hashes, problems, 'copied release:')
        for n in names + ['SHA256SUMS', 'SHA256SUMS.asc']:
            if not os.path.isfile(os.path.join(out3, 'download', n)):
                problems.append('copied release: download/%s is missing' % n)
        # 2c. a release on a code host: only SHA256SUMS is at hand, the sizes come from a list, the sources are on the page of the release
        rel2 = os.path.join(tmp, 'rel2')
        os.makedirs(rel2)
        for n in ('SHA256SUMS', 'SHA256SUMS.asc'):
            shutil.copy(os.path.join(rel, n), os.path.join(rel2, n))
        sizes = {'privos-%s-x86_64.iso' % v: 1093000000, 'privos-%s-x86_64.img.zst' % v: 783000000, 'privos-%s-build-tree.tar.zst' % v: 7600000, 'a.tar.xz': 5000000, 'b.tar.gz': 3000000}
        out4 = os.path.join(tmp, 'e')
        host = 'https://example.org/privos/releases'
        Site(out4, rel2, host + '/download/v%s' % v, False, 'https://example.org/privos/', 'https://example.org/privos/code', None,
             preview=True, sizes=sizes, sources_url=host + '/tag/v%s' % v).run()
        check_tree(out4, hashes, problems, 'release on a code host:')
        page = read(os.path.join(out4, 'index.html'))
        for need, why in (('783 MB', 'the size of the image from --sizes'), ('1.09 GB', 'the size of the ISO from --sizes'), ('8 MB', 'the total of the sources from --sizes'),
                          ('href="%s/tag/v%s"' % (host, v), 'the link of the sources to --sources-url'),
                          ('https://example.org/privos/code/issues', 'the link to the issues')):
            if need not in page:
                problems.append('release on a code host: %s is missing on the page' % why)
        if 'download/v%s/sources/' % v in page:
            problems.append('release on a code host: the sources link still points to a folder')
        # 3. a fill-in marker (text that only the maintainer can write) stops a build; none is in the documents at the moment
        try:
            Site(os.path.join(tmp, 'c'), None, None, False, None, None, None, preview=False).run()
            marker_now = False
        except BuildError as e:
            marker_now = 'filled in' in str(e)
        print('fill-in marker in the documents: %s' % ('yes (a build without --preview stops)' if marker_now else 'no'))
        # 4. the converter on every document
        for key, en_src, de_src in DOCS:
            for src in (en_src, de_src):
                if src:
                    body, heads = mdconv.convert(document(src))
                    for b in mdconv.lint(body):
                        problems.append('%s: %s' % (src, b))
        # 5. both languages have every text
        for k in T['en']:
            if k not in T['de']:
                problems.append('texts.py: "%s" is missing in German' % k)
        for k in T['de']:
            if k not in T['en']:
                problems.append('texts.py: "%s" is missing in English' % k)
        # 6. the build script of GitHub (ghbuild.py), against a stand-in for the gh program
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(HERE, 'ghbuild.py'), '--selftest'], capture_output=True, text=True)
        if r.returncode != 0:
            problems.append('ghbuild.py --selftest: ' + (r.stdout + r.stderr).strip().replace('\n', ' | ')[-400:])
    except (BuildError, mdconv.MdError) as e:
        problems.append('the build failed: %s' % e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for p in problems:
        print('  ' + p)
    print('site check: %d problem%s' % (len(problems), '' if len(problems) == 1 else 's'))
    return 1 if problems else 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('command', nargs='?', default='build', choices=['build', 'check'])
    ap.add_argument('--out', default=os.path.join(HERE, 'public'))
    ap.add_argument('--release', default=None)
    ap.add_argument('--base-url')
    ap.add_argument('--copy-release', action='store_true')
    ap.add_argument('--site-url')
    ap.add_argument('--repo-url')
    ap.add_argument('--gpg-fingerprint')
    ap.add_argument('--sizes', help='a JSON file {file name: bytes} for release files that are not in the release folder')
    ap.add_argument('--sources-url', help='the page where the source archives are (a code host has no folders); default: BASE_URL/sources/')
    ap.add_argument('--preview', action='store_true')
    a = ap.parse_args(argv)
    if a.command == 'check':
        return cmd_check()
    release = a.release
    if release is None and os.path.isfile(os.path.join(ROOT, 'dist', 'SHA256SUMS')):
        release = os.path.join(ROOT, 'dist')
    sizes = None
    if a.sizes:
        try:
            sizes = json.loads(read(a.sizes))
            if not isinstance(sizes, dict):
                raise ValueError('not an object')
        except (OSError, ValueError) as e:
            print('site: %s is not a JSON file {file name: bytes}: %s' % (a.sizes, e), file=sys.stderr)
            return 2
    try:
        site = Site(a.out, release, a.base_url, a.copy_release, a.site_url, a.repo_url, a.gpg_fingerprint, a.preview,
                    sizes=sizes, sources_url=a.sources_url)
        site.run()
    except (BuildError, mdconv.MdError) as e:
        print('site: %s' % e, file=sys.stderr)
        return 1
    for w in site.warnings:
        print('warning: ' + w)
    print('site: %d pages written to %s (version %s, %s)' % (len(site.pages), site.out, site.version,
                                                              'release data from %s' % release if site.rel else 'no release data: the download section says that the first release is not out yet'))
    if site.rel and not a.base_url and not a.copy_release:
        print('note: the download links point to download/ next to the pages; copy the release files there, use --copy-release, or give --base-url')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
