"""A small Markdown to HTML converter for the documents of PrivOS (README, docs/*.md). Standard library only.

It knows what those documents use: headings, paragraphs, bullet and numbered lists (nested, with wrapped lines), pipe tables, fenced
code, block quotes, rules, and inline code, bold, italic and links. All other text is escaped, so HTML in a document can never get
through. `convert()` returns the HTML and the list of headings; `lint()` finds Markdown that was left unconverted, so that a
construct this converter does not know shows up as a build error instead of as odd text on the page."""
import html
import re

LIST_RE = re.compile(r'^(\s*)([-*+]|\d+[.)])\s+(\S.*)$')
FENCE_RE = re.compile(r'^(\s*)(`{3,}|~{3,})\s*([\w+.-]*)\s*$')
HEAD_RE = re.compile(r'^(#{1,6})\s+(.*?)\s*#*\s*$')
HR_RE = re.compile(r'^\s{0,3}([-*_])(\s*\1){2,}\s*$')
SEP_RE = re.compile(r'^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$')
LINK_RE = re.compile(r'\[([^\]]+)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)')


class MdError(Exception):
    pass


def slugify(text):
    """the anchor of a heading, the way GitHub makes it (so that links written for GitHub keep working)"""
    s = text.strip().lower()
    s = re.sub(r'[^\w\- ]', '', s)
    return s.replace(' ', '-')


def indent_of(line):
    return len(line) - len(line.lstrip(' '))


def inline(text, link=None):
    """one run of text -> HTML. link(href, text) -> the href to write, or (href, new text); it raises MdError for a link that cannot be resolved"""
    keep = []                                               # finished HTML pieces, put back at the end

    def stash(s):
        keep.append(s)
        return '\x00%d\x00' % (len(keep) - 1)

    def code(m):
        c = m.group(2)
        if c.startswith(' ') and c.endswith(' ') and c.strip():
            c = c[1:-1]
        return stash('<code>%s</code>' % html.escape(c, quote=False))

    text = re.sub(r'(`+)(.+?)\1(?!`)', code, text)
    text = re.sub(r'\\([\\`*_|\[\]])', lambda m: stash(html.escape(m.group(1))), text)

    def a(m):
        href, label = m.group(2), m.group(1)
        if link is not None:
            got = link(href, label)
            href, label = got if isinstance(got, tuple) else (got, label)
        title = ' title="%s"' % html.escape(m.group(3)) if m.group(3) else ''
        ext = href.startswith(('http://', 'https://'))
        extra = ' rel="noopener noreferrer"' if ext else ''
        return stash('<a href="%s"%s%s>%s</a>' % (html.escape(href), title, extra, inline(label, link)))

    text = LINK_RE.sub(a, text)
    text = html.escape(text, quote=False)
    text = re.sub(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', r'<strong>\1</strong>', text)
    text = re.sub(r'(?<![\w*])\*(?=[^\s*])([^*]+?)(?<=[^\s*])\*(?![\w*])', r'<em>\1</em>', text)
    while '\x00' in text:
        new = re.sub(r'\x00(\d+)\x00', lambda m: keep[int(m.group(1))], text)
        if new == text:
            break
        text = new
    return text


def split_row(line):
    """the cells of a pipe table row; a pipe inside a cell is written \\|"""
    s = line.strip()
    if s.startswith('|'):
        s = s[1:]
    if s.endswith('|') and not s.endswith('\\|'):
        s = s[:-1]
    cells, cur, i = [], '', 0
    while i < len(s):
        c = s[i]
        if c == '\\' and i + 1 < len(s) and s[i + 1] == '|':
            cur += '|'
            i += 2
            continue
        if c == '|':
            cells.append(cur.strip())
            cur = ''
        else:
            cur += c
        i += 1
    cells.append(cur.strip())
    return cells


class Doc:
    def __init__(self, link=None):
        self.link = link
        self.heads = []                                     # (level, id, plain text)
        self.used = {}

    def head_id(self, text):
        base = slugify(re.sub(r'[`*]', '', text)) or 'section'
        n = self.used.get(base, 0)
        self.used[base] = n + 1
        return base if n == 0 else '%s-%d' % (base, n)

    def blocks(self, lines, in_item=False):
        out = []
        i, n = 0, len(lines)
        first = True
        while i < n:
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            m = FENCE_RE.match(line)
            if m:
                fence, lang = m.group(2), m.group(3)
                ind = len(m.group(1))
                body = []
                i += 1
                while i < n and not (lines[i].strip().startswith(fence[0] * len(fence)) and lines[i].strip().strip(fence[0]) == ''):
                    body.append(lines[i][ind:] if lines[i][:ind].strip() == '' else lines[i])
                    i += 1
                if i >= n:
                    raise MdError('a code block is not closed')
                i += 1
                cls = ' class="cmd"' if lang in ('bash', 'sh', 'shell') else ''
                out.append('<pre%s><code>%s</code></pre>' % (cls, html.escape('\n'.join(body), quote=False)))
                first = False
                continue
            m = HEAD_RE.match(line)
            if m and not in_item:
                level = len(m.group(1))
                plain = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', m.group(2))
                plain = re.sub(r'[`*]', '', plain)
                hid = self.head_id(m.group(2))
                self.heads.append((level, hid, plain))
                out.append('<h%d id="%s">%s</h%d>' % (level, hid, inline(m.group(2), self.link), level))
                i += 1
                first = False
                continue
            if HR_RE.match(line) and not LIST_RE.match(line):
                out.append('<hr>')
                i += 1
                first = False
                continue
            if line.lstrip().startswith('>'):
                quote = []
                while i < n and lines[i].lstrip().startswith('>'):
                    quote.append(re.sub(r'^\s*>\s?', '', lines[i]))
                    i += 1
                out.append('<blockquote>%s</blockquote>' % self.blocks(quote))
                first = False
                continue
            if line.lstrip().startswith('|') and i + 1 < n and SEP_RE.match(lines[i + 1]) and '-' in lines[i + 1]:
                head = split_row(line)
                aligns = []
                for c in split_row(lines[i + 1]):
                    aligns.append('right' if c.endswith(':') and not c.startswith(':') else ('center' if c.startswith(':') and c.endswith(':') else ''))
                i += 2
                rows = []
                while i < n and lines[i].lstrip().startswith('|'):
                    rows.append(split_row(lines[i]))
                    i += 1

                def cell(tag, text, k):
                    cls = ' class="%s"' % aligns[k] if k < len(aligns) and aligns[k] else ''
                    return '<%s%s>%s</%s>' % (tag, cls, inline(text, self.link), tag)

                t = ['<div class="tablewrap"><table>', '<thead><tr>%s</tr></thead>' % ''.join(cell('th', c, k) for k, c in enumerate(head)), '<tbody>']
                for r in rows:
                    r = (r + [''] * len(head))[:max(len(head), len(r))]
                    t.append('<tr>%s</tr>' % ''.join(cell('td', c, k) for k, c in enumerate(r)))
                t.append('</tbody></table></div>')
                out.append('\n'.join(t))
                first = False
                continue
            m = LIST_RE.match(line)
            if m:
                html_list, i = self.list(lines, i)
                out.append(html_list)
                first = False
                continue
            para = [line.strip()]
            i += 1
            while i < n and lines[i].strip() and not FENCE_RE.match(lines[i]) and not (HEAD_RE.match(lines[i]) and not in_item) \
                    and not LIST_RE.match(lines[i]) and not lines[i].lstrip().startswith(('>', '|')) and not HR_RE.match(lines[i]):
                para.append(lines[i].strip())
                i += 1
            body = inline(' '.join(para), self.link)
            out.append(body if (in_item and first) else '<p>%s</p>' % body)
            first = False
        return '\n'.join(out)

    def list(self, lines, i):
        n = len(lines)
        m = LIST_RE.match(lines[i])
        base = len(m.group(1))
        ordered = m.group(2)[0].isdigit()
        start = int(re.match(r'\d+', m.group(2)).group(0)) if ordered else None
        items = []
        while i < n:
            m = LIST_RE.match(lines[i])
            if not m or len(m.group(1)) != base or m.group(2)[0].isdigit() != ordered:
                break
            offset = len(m.group(1)) + len(m.group(2)) + 1
            body = [m.group(3)]
            i += 1
            while i < n:
                ln = lines[i]
                if not ln.strip():
                    j = i
                    while j < n and not lines[j].strip():
                        j += 1
                    if j < n and indent_of(lines[j]) > base:        # the item goes on after a blank line
                        body.extend([''] * (j - i))
                        i = j
                        continue
                    break
                if indent_of(ln) > base:
                    body.append(ln[min(offset, indent_of(ln)):] if indent_of(ln) >= offset else ln.lstrip())
                    i += 1
                    continue
                break
            items.append(self.blocks(body, in_item=True))
            while i < n and not lines[i].strip():                    # a blank line between items: the list goes on if the next line is an item of this list
                j = i
                while j < n and not lines[j].strip():
                    j += 1
                nm = LIST_RE.match(lines[j]) if j < n else None
                if nm and len(nm.group(1)) == base and nm.group(2)[0].isdigit() == ordered:
                    i = j
                break
        tag = 'ol' if ordered else 'ul'
        attr = ' start="%d"' % start if ordered and start not in (None, 1) else ''
        return '<%s%s>\n%s\n</%s>' % (tag, attr, '\n'.join('<li>%s</li>' % it for it in items), tag), i


def convert(text, link=None):
    """Markdown text -> (HTML, [(level, id, text) of the headings])"""
    d = Doc(link)
    return d.blocks(text.replace('\r\n', '\n').replace('\t', '    ').split('\n')), d.heads


def lint(fragment):
    """-> list of problems: Markdown that is still in the HTML text (outside code)"""
    bad = []
    stripped = re.sub(r'<pre\b.*?</pre>', '', fragment, flags=re.S)
    stripped = re.sub(r'<code\b.*?</code>', '', stripped, flags=re.S)
    stripped = re.sub(r'<h[1-6]\b.*?</h[1-6]>', '', stripped, flags=re.S)           # "1. Get the image" is a title, not a list
    stripped = re.sub(r'</?(strong|em|a)\b[^>]*>', '', stripped)                   # inline tags do not start a new line
    text = re.sub(r'<[^>]+>', '\n', stripped)
    for line in text.split('\n'):
        s = line.strip()
        if not s:
            continue
        if '**' in s:
            bad.append('a bold marker is left: ' + s[:80])
        if '`' in s:
            bad.append('a backtick is left: ' + s[:80])
        if re.search(r'\]\([^)]*\)', s):
            bad.append('a link is left unconverted: ' + s[:80])
        if s.startswith('|') or s.startswith('#'):
            bad.append('a table row or heading is left: ' + s[:80])
        if re.match(r'^[-*+]\s', s) or re.match(r'^\d+[.)]\s', s):
            bad.append('a list marker is left: ' + s[:80])
    return bad
