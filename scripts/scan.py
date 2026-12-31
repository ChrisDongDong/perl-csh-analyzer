"""Collect static Perl/csh evidence. No target code is imported or executed."""
import argparse
import codecs
import json
import os
from pathlib import Path
import re
import shlex
import sys


SUFFIX = {'.pl': 'perl', '.pm': 'perl', '.csh': 'csh', '.tcsh': 'csh'}
SKIP = {'.git', '.codegraph', '.venv', 'node_modules', '__pycache__'}
DYNAMIC = re.compile(r'[$@*?\x60{}~]|\[|\$\(')
TAGS = {
    '定义': r'^\s*(?:package|sub|alias)\b',
    '调用': r'\b(?:system|exec|source|require|use|do|perl|t?csh|qx)\b|\x60|\b\w+\s*\(',
    '参数': r'\b(?:GetOptions\w*|shift|ARGV|argv)\b|@_',
    '环境': r'\b(?:setenv|unsetenv|ENV)\b|\$\?\w+',
    '变量': r'\b(?:set|unset|my|our|local|state)\b|[$@%]\w+.*(?:=|\+\+|--)|^@\s',
    '目录': r'\b(?:cd|chdir|pushd|popd|cwd|getcwd)\b',
    '分支': r'\b(?:if|elsif|else|unless|while|for|foreach|switch|case|goto|next|last|until|break)\b',
    '文件或流': r'\b(?:open|close|print|printf|read|write|unlink|rename|mkdir|rmdir|rm|mv|cp|touch|cat|tee)\b',
    '状态': r'\b(?:status|exit|die|warn|eval|return|wait|waitpid)\b|\$[!?@]',
}
PATTERNS = {name: re.compile(pattern) for name, pattern in TAGS.items()}
# Preserve quoted words when removing trailing comments or splitting statements.
TOKEN = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\x60[^\x60]*\x60|\\.|\$#\w+|\$#|#.*|;|[^"'\x60\\$#;]+|.''')


def detect(path, head):
    if head.startswith('#!'):
        match = re.search(r'(?:^|[!/\s])((?:t?csh)|perl)(?:[\d.]+|\.exe)?(?=\s|$)', head, re.I)
        if match:
            return 'perl' if match[1].lower() == 'perl' else 'csh'
    if path.suffix == '.t' and re.search(r'(?m)^\s*(?:use|require|my|sub|ok|plan|is)\b', head):
        return 'perl'
    return SUFFIX.get(path.suffix.lower())


def syntax_only(code):
    """Mask literals for keyword matching while keeping token offsets intact."""
    return ''.join(' ' * len(token) if token.startswith(("'", '"')) else token
                   for token in TOKEN.findall(code))


def classify(code, language):
    syntax = syntax_only(code)
    tags = [name for name, pattern in PATTERNS.items() if pattern.search(syntax)]
    if language == 'csh' and re.search(r'[<>]|(?<!\|)\|(?!\|)', syntax):
        if '文件或流' not in tags:
            tags.append('文件或流')
    return tags


def statements(text, language):
    pending = ''
    pod = False
    for number, line in enumerate(text.splitlines(), 1):
        if language == 'perl':
            if re.match(r'^=(?!cut\b)\w+', line):
                pod = True
            if pod:
                pod = not line.startswith('=cut')
                continue
            if re.match(r'^__(?:DATA|END)__\b', line):
                break
        if not pending:
            start = number
        for match in TOKEN.finditer(line):
            token = match[0]
            if token.startswith('#'):
                break
            if token == ';':
                if pending.strip():
                    yield start, pending.strip()
                pending = ''
                start = number
            else:
                pending += token
        pending = pending.strip()
        if pending.endswith('\\'):
            pending = pending[:-1] + ' '
        elif language == 'perl' and pending.endswith(('(', ',')):
            pending += ' '
        elif pending:
            yield start, pending
            pending = ''
    if pending.strip():
        yield start, pending.strip()


def words(command, perl_list=False):
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ''
    if perl_list:
        lexer.whitespace += ','
    try:
        return list(lexer)
    except ValueError:
        return []


def perl_calls(code):
    module = re.match(r'^(use|require|do)\s+(.+)', code)
    if module:
        kind, expr = module.groups()
        args = words(expr, True)
        if not args or args[0] in ('strict', 'warnings', 'utf8', 'feature', 'lib', '{'):
            return
        name = args[0]
        if not re.match(r'^v?\d', name):
            if re.fullmatch(r'[\w:]+', name) and not expr.startswith(("'", '"')):
                name = name.replace('::', '/') + '.pm'
            yield kind, name, 'perl'
        return
    call = re.search(r'\b(system|exec)\b', syntax_only(code))
    if call:
        expr = code[call.end():].strip().removeprefix('(').removesuffix(')')
        args = words(expr, True)
        if len(args) == 1:
            args = words(args[0])
        yield from command_target(call[1], args)
    for match in re.finditer(r'\x60([^\x60]+)\x60|\bqx\s*(?:\{([^}]*)\}|\(([^)]*)\)|/([^/]*)/)', code):
        if syntax_only(code)[match.start()] != ' ':
            yield from command_target('capture', words(next(part for part in match.groups() if part is not None)))


def command_target(kind, args):
    if not args:
        return
    command = Path(args[0]).name.lower().removesuffix('.exe')
    if command == 'source':
        if len(args) > 1:
            yield 'source', args[1], 'csh'
    elif command in ('perl', 'csh', 'tcsh'):
        language = 'perl' if command == 'perl' else 'csh'
        rest = args[1:]
        while rest and rest[0].startswith('-'):
            flag = rest.pop(0)
            if flag == '--':
                break
            if flag in ('-e', '-E', '-c'):
                return
            if flag == '-I' and rest:
                rest.pop(0)
        if rest:
            yield kind + '/' + command, rest[0], language
    elif args[0].startswith(('./', '../', '/', '$', '@')) or Path(args[0]).suffix in SUFFIX:
        yield kind, args[0], None


def calls(code, language):
    if language == 'perl':
        yield from perl_calls(code)
    else:
        command = re.sub(r'^if\s*\(.*?\)\s*', '', code)
        for segment in re.split(r'\s+(?:\|\|?|&&)\s+', command):
            yield from command_target('child', words(segment))
        for inner in re.findall(r'\x60([^\x60]+)\x60', code):
            yield from command_target('capture', words(inner))


class Scanner:
    def __init__(self, args):
        self.root = args.root.resolve()
        self.encoding = args.encoding
        self.focus = args.focus
        self.includes = tuple((self.root / item).resolve() for item in args.include)
        self.files = {}
        self.edges = []
        self.events = []
        self.notes = []
        self.active = set()
        self.finished = {}

    def relative(self, path):
        if path is None:
            return '?'
        return path.relative_to(self.root).as_posix()

    def directory(self, cwd, name):
        if DYNAMIC.search(name) or (cwd is None and not Path(name).is_absolute()):
            return None
        path = (Path(name) if cwd is None else cwd / name).resolve()
        if path.is_relative_to(self.root) and path.is_dir():
            return path
        return None

    def resolve(self, kind, name, cwd, includes):
        if DYNAMIC.search(name):
            return None, 'dynamic'
        bases = [cwd]
        if kind in ('use', 'require', 'do') and not name.startswith(('./', '../')):
            bases = [*includes, cwd, self.root / 'lib', self.root]
        for base in bases:
            if base is None and not Path(name).is_absolute():
                continue
            path = (Path(name) if base is None else base / name).resolve()
            if not path.is_relative_to(self.root):
                continue
            if path.is_file():
                return path, 'candidate'
        return None, 'unresolved'

    def visit(self, path, cwd, language=None, includes=None):
        if includes is None:
            includes = self.includes
        key = path, cwd, language, includes
        if key in self.finished:
            return self.finished[key]
        label = self.relative(path)
        try:
            text = path.read_text(encoding=self.encoding).lstrip('\ufeff')
        except (OSError, UnicodeError) as error:
            self.notes.append(f'{label} 读取失败 {error}')
            return None
        language = language or detect(path, text[:4096])
        if not language:
            self.notes.append(f'{label} 语言待定，指定 --language 或核对解释器')
            return None
        self.files[label] = language
        self.active.add(path)
        for line, code in statements(text, language):
            tags = classify(code, language)
            if self.focus in code and (tags or self.focus or code not in ('}', '{')):
                self.events.append(dict(file=label, line=line, cwd=self.relative(cwd),
                                        tags=tags, code=code))
            lib = re.match(r'^use\s+lib\s+(.+)', code)
            if lib and language == 'perl':
                for item in reversed(words(lib[1], True)):
                    directory = self.directory(cwd, item)
                    if directory:
                        includes = (directory, *includes)
            change = re.match(r'^(?:cd|chdir|pushd|popd)\b\s*\(?\s*(.*)', code)
            if change:
                args = words(change[1].removesuffix(')'))
                cwd = self.directory(cwd, args[0]) if args else None
                if cwd is None:
                    self.notes.append(f'{label}:{line} 工作目录待定')
            for kind, name, hint in calls(code, language):
                target, state = self.resolve(kind, name, cwd, includes)
                if target in self.active:
                    state = 'cycle'
                elif target and len(self.active) >= 100:
                    state = 'depth-limit'
                edge = dict(file=label, line=line, kind=kind, name=name, cwd=self.relative(cwd),
                            target=self.relative(target) if target else None, state=state)
                self.edges.append(edge)
                if state == 'candidate':
                    inherited = includes if kind in ('use', 'require', 'do') else self.includes
                    result = self.visit(target, cwd, hint, inherited)
                    if kind == 'source':
                        cwd = result
                elif kind == 'source':
                    cwd = None
        self.active.remove(path)
        self.finished[key] = cwd
        return cwd

    def discover(self):
        for folder, dirs, names in os.walk(self.root):
            base = Path(folder)
            dirs[:] = sorted(d for d in dirs if d not in SKIP and (base / d).resolve() == base / d)
            for name in sorted(names):
                path = (base / name).resolve()
                if not path.is_relative_to(self.root) or not path.is_file():
                    continue
                if path.suffix.lower() in SUFFIX:
                    yield path
                elif path.suffix in ('', '.t'):
                    try:
                        with path.open('rb') as stream:
                            head = stream.read(4096).decode(self.encoding, errors='replace').lstrip('\ufeff')
                        if detect(path, head):
                            yield path
                    except OSError as error:
                        self.notes.append(str(error))

    def report(self, output):
        if output == 'json':
            print(json.dumps(dict(files=self.files, edges=self.edges, events=self.events,
                                  notes=self.notes), ensure_ascii=False, indent=2))
            return
        print('# 静态候选关系（需结合分支核实）')
        for path, language in self.files.items():
            print(f'- {path} ({language})')
        print('\n## 调用与加载\n')
        for edge in self.edges:
            target = edge['target'] or edge['name']
            print(f"- {edge['file']}:{edge['line']} [{edge['kind']}] → {target} ({edge['state']}, cwd={edge['cwd']})")
        print('\n## 源码线索\n')
        for event in self.events:
            labels = '、'.join(event['tags']) or '语句'
            print(f"- {event['file']}:{event['line']} [{labels}] cwd={event['cwd']}  {event['code']}")
        for note in self.notes:
            print(f'- {note}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('entries', nargs='*', type=Path)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--cwd', default='.')
    parser.add_argument('-I', dest='include', action='append', default=[])
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--language', choices=('perl', 'csh'))
    parser.add_argument('--focus', default='')
    parser.add_argument('--format', choices=('markdown', 'json'), default='markdown')
    parser.add_argument('--encoding', default='utf-8')
    args = parser.parse_args()
    if args.all == bool(args.entries) or (args.all and args.language):
        parser.error('指定入口文件，或单独使用 --all 自动识别')
    try:
        codecs.lookup(args.encoding)
    except LookupError:
        parser.error('未知编码 ' + args.encoding)
    scanner = Scanner(args)
    cwd = (scanner.root / args.cwd).resolve()
    if not cwd.is_relative_to(scanner.root) or not cwd.is_dir():
        parser.error('--cwd 必须是项目内已有目录')
    entries = scanner.discover() if args.all else args.entries
    for item in entries:
        path = (scanner.root / item).resolve()
        if not path.is_relative_to(scanner.root) or not path.is_file():
            parser.error(f'入口须为项目内文件 {item}')
        scanner.visit(path, cwd, args.language)
    scanner.report(args.format)
    return 0 if scanner.files else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
