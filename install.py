"""Install the shared Blender skill and optional project-local MCP entries."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

VERSION = '1.0.0'
REPO = Path(__file__).absolute().parent
SKILL = Path('.agents/skills/blender-modeling')
STAMP = '.blender-skill.json'
BEGIN = '# BEGIN blender-skill (managed)'
END = '# END blender-skill (managed)'


class Refuse(Exception):
    pass


def check(condition, message):
    if not condition:
        raise Refuse(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def absolute(path):
    return Path(os.path.abspath(path.expanduser()))


def inspect_path(path):
    """lstat also sees dangling links and Windows junctions before Python 3.12."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    check(not stat.S_ISLNK(info.st_mode) and not (
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ), 'Symlink or reparse point; use real directories.')
    if stat.S_ISDIR(info.st_mode):
        return 'dir'
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Special or hard-linked file.')
    return 'file'


def guard(path, kind, *, optional=False):
    for parent in reversed(path.parents):
        check(inspect_path(parent) != 'file', 'Expected a directory, found a file.')
    found = inspect_path(path)
    check(found == kind or (optional and not found), f'Missing or incorrect {kind}: {path.name}')
    return bool(found)


def tree(root, *, source=False):
    files = {}

    def visit(folder):
        for path in folder.iterdir():
            name = path.relative_to(root).as_posix()
            if inspect_path(path) == 'dir':
                if path.name != '__pycache__':
                    files[name] = None
                visit(path)
            elif path.suffix in ('.pyc', '.pyo'):
                check(source or path.parent.name == '__pycache__', 'Unexpected bytecode in installed skill.')
            else:
                files[name] = path.read_bytes()
    visit(root)
    return files


def tree_hash(files):
    index = {k: None if v is None else digest(v) for k, v in files.items()}
    return digest(json.dumps(index, sort_keys=True).encode())


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), 'Duplicate JSON keys.')
    return obj


def pi_config(text, entry, state):
    # Splice just one value. Keep even whitespace and number spelling elsewhere.
    decoder = json.JSONDecoder(object_pairs_hook=unique, parse_constant=lambda _: check(False, 'Invalid JSON.'))
    doc = decoder.decode(text)
    check(isinstance(doc, dict) and isinstance(doc.get('mcpServers', {}), dict), 'Invalid Pi config.')
    value = json.dumps(dict(entry, exposure='direct'), ensure_ascii=False)
    previous = state.get('pi')
    state['pi'] = digest(value.encode())

    def skip(pos):
        return re.compile(r'\s*').match(text, pos).end()

    def splice(obj, start, key):
        pos = skip(start + 1)
        if key not in obj:
            addition = '"blender": ' + value
            if key == 'mcpServers':
                addition = '"mcpServers": {' + addition + '}'
            return text[:pos] + addition + (', ' if obj else '') + text[pos:]
        while True:
            name, end = decoder.raw_decode(text, pos)
            pos = skip(skip(end) + 1)  # colon
            if name == key == 'mcpServers':
                return splice(obj[key], pos, 'blender')
            _, end = decoder.raw_decode(text, pos)
            if name == key:
                check(digest(text[pos:end].encode()) == previous, 'Foreign or edited Pi blender entry.')
                return text[:pos] + value + text[end:]
            pos = skip(skip(end) + 1)  # comma
    return splice(doc, skip(0), 'mcpServers')


def simple_toml(text, after_block=False):
    """3.10: accept only easy-to-classify, single-line settings outside our block."""
    message = 'Ambiguous/conflicting Codex TOML; review it or use Python 3.11+.'
    names = []
    seen = set()
    for line in text.split('\n'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        table = re.fullmatch(r'\[\s*([\w-]+(?:\s*\.\s*[\w-]+)*)\s*\]\s*(?:#.*)?', line)
        if table:
            names = re.split(r'\s*\.\s*', table[1])
            check(names[:2] != ['mcp_servers', 'blender'], message)
            key = tuple(names)
            after_block = False
        else:
            pair = re.fullmatch(r'([\w-]+)\s*=\s*(.+)', line)
            check(not after_block and pair and pair[1] != 'mcp_servers'
                  and names + [pair[1]] != ['mcp_servers', 'blender'], message)
            try:
                val, end = json.JSONDecoder().raw_decode(pair[2])
            except ValueError:
                raise Refuse(message) from None
            check(val is not None and not isinstance(val, dict) and pair[2][end:].strip()[:1] in ('', '#'), message)
            key = (*names, pair[1])
        check(key not in seen, message)
        seen.add(key)


def codex_config(text, entry, state):
    nl = '\r\n' if '\r\n' in text else '\n'
    lines = [f'{key} = {json.dumps(val, ensure_ascii=False)}' for key, val in entry.items()]
    block = nl.join([BEGIN, '[mcp_servers.blender]', *lines, END])
    if BEGIN in text or END in text:
        prefix, _, rest = text.partition(BEGIN)
        body, _, suffix = rest.partition(END)
        check(text.count(BEGIN) == text.count(END) == 1 and (not prefix or prefix.endswith('\n'))
              and (not suffix or suffix.startswith(('\n', '\r\n')))
              and digest((BEGIN + body + END).encode()) == state.get('codex'),
              'Foreign or edited Codex managed block.')
    else:
        prefix = text + (nl if text and not text.endswith('\n') else '')
        suffix = nl
    result = prefix + block + suffix
    if tomllib:
        try:
            tomllib.loads(prefix)  # never replace a marker inside a multiline string
            servers = tomllib.loads(result).get('mcp_servers')
            check(isinstance(servers, dict) and servers.get('blender') == entry,
                  'Conflicting Codex blender settings.')
        except ValueError:
            raise Refuse('Invalid TOML or conflicting Codex blender table.') from None
    else:
        simple_toml(prefix)
        simple_toml(suffix, after_block=True)
    state['codex'] = digest(block.encode())
    return result


def interpreter(opts):
    env = REPO / '.venv'
    exe = env / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    commands = []
    if opts.python:
        exe = absolute(opts.python)
    elif guard(env, 'dir', optional=True):
        guard(exe.parent, 'dir')
        if opts.bootstrap:
            marker = env / STAMP
            check(guard(marker, 'file', optional=True), 'Existing .venv; omit --bootstrap or move it aside.')
            guard(env / 'pyvenv.cfg', 'file')
            guard(REPO / 'mcp/requirements.txt', 'file')
            check(marker.read_text('ascii') == digest((REPO / 'mcp/requirements.txt').read_bytes()),
                  'Requirements changed; move the old venv aside before bootstrapping.')
    elif opts.bootstrap:
        req = REPO / 'mcp/requirements.txt'
        guard(req, 'file')
        commands = [[sys.executable, '-I', '-m', 'venv', '--copies', str(env)],
                    [str(exe), '-I', '-m', 'pip', '--isolated', '--require-virtualenv',
                     '--disable-pip-version-check', '--no-input', 'install', '-r', str(req)]]
    else:
        exe = Path(sys.executable)
    if not commands:
        # POSIX virtualenv interpreters are commonly symlinks. Do not resolve them.
        if os.name == 'nt':
            guard(exe, 'file')
            check(exe.suffix.lower() == '.exe', 'Use a Python .exe file.')
        check(exe.is_file() and os.access(exe, os.X_OK), 'Missing Python executable.')
    return exe, commands


def commit(root, changes):
    # Stage everything first, keeping originals until the last rename succeeds.
    temp = Path(tempfile.mkdtemp(prefix='.blender-install-', dir=root))
    undo = []
    try:
        for i, (dest, (_, data)) in enumerate(changes.items()):
            stage = temp / str(i)
            if isinstance(data, dict):
                stage.mkdir()
                for name, content in data.items():
                    path = stage / name
                    if content is None:
                        path.mkdir(parents=True, exist_ok=True)
                    else:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(content)
            else:
                stage.write_bytes(data)
        for i, (dest, (before, data)) in enumerate(changes.items()):
            directory = isinstance(data, dict)
            current = None
            if guard(dest, 'dir' if directory else 'file', optional=True):
                current = tree(dest) if directory else dest.read_bytes()
            check(current == before, 'Project changed during installation; retry.')
            dest.parent.mkdir(parents=True, exist_ok=True)
            if current is not None:
                if not directory:
                    shutil.copymode(dest, temp / str(i))
                backup = temp / f'old{i}'
                dest.rename(backup)
                undo.append((backup, dest))
            stage = temp / str(i)
            stage.rename(dest)
            undo.append((dest, stage))
    except BaseException:
        for src, dest in reversed(undo):
            src.rename(dest)
        shutil.rmtree(temp)
        raise
    shutil.rmtree(temp)


def install(opts):
    root = absolute(opts.root)
    guard(root, 'dir')
    home = Path.home().resolve()
    protected = [home / name for name in ('.agents', '.pi', '.codex')]
    protected += [absolute(Path(os.environ[k])) for k in ('CODEX_HOME', 'PI_CODING_AGENT_DIR') if os.getenv(k)]
    check(root != root.parent and not root.samefile(home) and not any(
        root.is_relative_to(p) or p in (root / '.agents', root / '.pi', root / '.codex') for p in protected
    ), 'Choose a project, not a home, filesystem root or user settings directory.')
    source = REPO / 'skills/blender-modeling'
    dest = root / SKILL
    check(not root.is_relative_to(source) and not REPO.is_relative_to(dest), 'Source and target overlap.')
    guard(source, 'dir')
    files = tree(source, source=True)
    check(files.get('SKILL.md') and files.get('scripts/blender_cli.py') and STAMP not in files,
          'Missing or invalid source skill.')
    state = {}
    old = None
    if guard(dest, 'dir', optional=True):
        old = tree(dest)
        check(old.get(STAMP), 'Foreign skill directory; move it aside first.')
        state = json.loads(old[STAMP], object_pairs_hook=unique)
        existing = {k: v for k, v in old.items() if k != STAMP}
        check(isinstance(state, dict) and state.get('tree') == tree_hash(existing),
              'Edited skill; move it aside first.')
    previous = state.copy()
    state.update(version=VERSION, tree=tree_hash(files))
    changes = {}
    commands = []
    print('APPLY' if opts.apply else 'DRY-RUN', VERSION, root)
    if opts.pi or opts.codex:
        workspace = absolute(opts.workspace) if opts.workspace else root
        guard(workspace, 'dir')
        server = REPO / 'mcp/server.py'
        guard(server, 'file')
        exe, commands = interpreter(opts)
        args = [str(server), '--workspace', str(workspace)] + (['--live'] if opts.live else [])
        entry = dict(command=str(exe), args=args)
        print('MCP:', exe, 'workspace:', workspace, 'live read-only:', opts.live, 'scripts: off')
        for enabled, name, merge in [(opts.pi, '.pi/mcp.json', pi_config),
                                     (opts.codex, '.codex/config.toml', codex_config)]:
            if enabled:
                path = root / name
                data = path.read_bytes() if guard(path, 'file', optional=True) else None
                empty = '{}' if merge is pi_config else ''
                text = data.decode('utf-8') if data is not None else empty
                output = merge(text, entry, state).encode('utf-8')
                if output != data:
                    changes[path] = (data, output)
    stamp = json.dumps(state, indent=2).encode()
    if previous.get('tree') != state['tree']:
        files[STAMP] = stamp
        changes[dest] = (old, files)
    elif previous != state:
        changes[dest / STAMP] = (old[STAMP], stamp)
    if commands:
        print('Create checkout .venv and pip install -r mcp/requirements.txt (may download)')
    for path in changes:
        print('Update' if path.exists() else 'Create', path.relative_to(root))
    if not changes and not commands:
        print('Already up to date.')
    if opts.apply:
        for command in commands:
            subprocess.run(command, cwd=REPO, check=True, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, PIP_CONFIG_FILE=os.devnull),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if commands:
            guard(REPO / '.venv', 'dir')
            with (REPO / '.venv' / STAMP).open('x', encoding='ascii') as marker:
                marker.write(digest((REPO / 'mcp/requirements.txt').read_bytes()))
        if changes:
            commit(root, changes)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('--root', '--project', type=Path, default=Path('.'), help='existing project (default: cwd)')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--apply', action='store_true', help='actually write the planned changes')
    action.add_argument('--dry-run', action='store_true', help='preview only (default)')
    parser.add_argument('--pi', action='store_true', help='configure project Pi MCP')
    parser.add_argument('--codex', action='store_true', help='configure project Codex MCP')
    parser.add_argument('--workspace', type=Path, help='existing MCP workspace (default: project root)')
    parser.add_argument('--live', action='store_true', help='enable read-only live bridge support')
    python = parser.add_mutually_exclusive_group()
    python.add_argument('--python', type=Path, help='trusted MCP Python executable instead of checkout .venv')
    python.add_argument('--bootstrap', action='store_true', help='create checkout .venv and install MCP dependencies')
    opts = parser.parse_args(argv)
    if not (opts.pi or opts.codex) and (opts.workspace or opts.live or opts.python or opts.bootstrap):
        parser.error('MCP options require --pi and/or --codex')
    try:
        install(opts)
    except Refuse as exc:
        print('Refused:', exc, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError:
        print('Bootstrap failed. Check the checkout .venv before retrying.', file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError):
        print('Check paths, access, UTF-8 and configuration syntax. See docs/install.md.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
        sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')
    raise SystemExit(main())
