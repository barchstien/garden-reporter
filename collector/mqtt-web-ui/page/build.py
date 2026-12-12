"""Builds the page from its parts, into the folder built/ next to this file: index.html, core.js and themes.js.

Usage: python3 build.py

The service serves these 3 files, and nothing else of this folder. The Dockerfile runs this script when it builds the image.

A theme is one file of themes/, named after its id. It holds, in any order:
  <style> ... </style>      its style sheet (optional),
  the markup of the page,
  <script> ... </script>    what it draws by code, registered with App.theme('id', function) (optional).
build.py puts the three kinds apart:
  each style sheet becomes <style data-theme="id" media="not all"> in index.html, at the mark @@theme-styles@@ of shell.html;
      core.js switches on the one of the current theme;
  each markup is stored in <script type="text/html" data-theme-body="id">, at the mark @@theme-bodies@@;
      core.js copies it into <div id="app">;
  the scripts are joined in themes.js: the page loads its scripts from the service only, none is written in index.html.
SHARED lists the style sheets used by several themes; ORDER must list the same ids as THEMES in core.js.
In shell.html, a theme or a part, a line "@@name@@" is replaced by parts/name.html (a part may name other parts).

index.html carries the version of the page, <meta name="build">: the first 12 characters of the SHA-256 of the 3 files.
The service tells it to each open page, and a page that holds another version loads the new one.
"""
import hashlib
import pathlib
import re
import textwrap

here = pathlib.Path(__file__).resolve().parent
out = here / 'built'

ORDER = ['owls', 'paper', 'remote']
SHARED = [('owls paper', 'w2.css')]

INCLUDE = re.compile(r'(?m)^([ \t]*)@@([\w-]+)@@[ \t]*$')
PAD = '    '


def read(*path):
    return here.joinpath(*path).read_text(encoding='utf-8')


def indent(text, pad):
    return '\n'.join((pad + line) if line.strip() else '' for line in text.strip('\n').split('\n'))


def expand(text, depth=0):
    """Replaces every "@@name@@" line by the part of that name, at the indentation of the line."""
    if depth > 6:
        raise SystemExit('the parts include each other in a loop')

    def part(m):
        if m.group(2).startswith('theme-'):
            return m.group(0)
        return indent(expand(read('parts', m.group(2) + '.html'), depth + 1), m.group(1))

    return INCLUDE.sub(part, text)


def theme(name):
    text = expand(read('themes', name + '.html'))
    style = '\n'.join(textwrap.dedent(s) for s in re.findall(r'(?s)<style>(.*?)</style>', text))
    script = '\n'.join(textwrap.dedent(s) for s in re.findall(r'(?s)<script>(.*?)</script>', text))
    body = textwrap.dedent(re.sub(r'(?s)<style>.*?</style>|<script>.*?</script>', '', text))
    for bad in ('</script', '<!--', '<style', '<script'):
        if bad in body.lower():
            raise SystemExit(f'{name}: the markup of a theme cannot hold "{bad}"')
    if "App.theme('" in script and f"App.theme('{name}'" not in script:
        raise SystemExit(f'{name}: its script registers another theme')
    return style, body, script


core = read('core.js')
for name in ORDER:
    if f"id: '{name}'" not in core:
        raise SystemExit(f'core.js does not list the theme "{name}" in THEMES')

styles = [f'<style data-theme="{ids}" media="not all">\n{indent(read("themes", name), PAD)}\n</style>' for ids, name in SHARED]
bodies, scripts = [], []
for name in ORDER:
    style, body, script = theme(name)
    if style.strip():
        styles.append(f'<style data-theme="{name}" media="not all">\n{indent(style, PAD)}\n</style>')
    bodies.append(f'<script type="text/html" data-theme-body="{name}">\n{indent(body, PAD)}\n</script>')
    if script.strip():
        scripts.append(f'/* theme {name} */\n' + script.strip('\n'))
blocks = {'theme-styles': '\n'.join(styles), 'theme-bodies': '\n'.join(bodies)}
page = INCLUDE.sub(lambda m: indent(blocks[m.group(2)], m.group(1)), expand(read('shell.html')))
themes = "/* What the themes draw by code. Built by build.py from the <script> of each file of themes/. */\n'use strict';\n\n" + '\n\n'.join(scripts) + '\n'

if page.count('@@build@@') != 1:
    raise SystemExit('shell.html must hold the mark @@build@@ once')
build = hashlib.sha256('\0'.join((page, core, themes)).encode('utf-8')).hexdigest()[:12]
page = page.replace('@@build@@', build)
left = re.findall(r'@@[^@\n]*@@', page)
if left:
    raise SystemExit(f'not replaced: {left}')

out.mkdir(exist_ok=True)
for name, text in (('index.html', page), ('core.js', core), ('themes.js', themes)):
    (out / name).write_text(text, encoding='utf-8')
    print(f'built/{name}: {len(text.splitlines())} lines, {len(text.encode("utf-8"))} bytes')
print('version of the page:', build)
