"""Start the local services; Ctrl+C stops them. Logs stay in .runtime/logs.

By default one process is started: the FastAPI backend, which serves the web UI at
``/app/`` (ADR 0031), its ``/api/v2`` routes, the programmatic routes and ``/docs``.
``--legacy-ui`` also starts the old Streamlit UI, kept for one release after the
switch to the web UI as the rollback path.

    start.py              start the backend and web UI (foreground; Ctrl+C stops it)
    start.py --legacy-ui  also start the Streamlit UI
    start.py --status     report whether the services this launcher started are running
    start.py --stop       stop only the processes this launcher started

The launcher records the PIDs it started in ``.runtime/services.json``. ``--stop``
verifies each PID still belongs to this project (its command line names uvicorn or
streamlit and the repository path) before terminating it, and never touches an
unrelated listener on the same port.
"""
from pathlib import Path
import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PID_FILE_NAME = 'services.json'
_MARKERS = ('uvicorn', 'streamlit')


def pid_file(root: Path = ROOT) -> Path:
    return root / '.runtime' / PID_FILE_NAME


def write_pids(root: Path, services: dict) -> None:
    path = pid_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(services, indent=2), encoding='utf-8')


def read_pids(root: Path = ROOT) -> dict:
    try:
        data = json.loads(pid_file(root).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {name: pid for name, pid in data.items() if isinstance(pid, int) and pid > 0}


def command_line(pid: int) -> str:
    """The command line of ``pid`` as text, or '' if the process is gone or unreadable."""
    try:
        if sys.platform == 'win32':
            result = subprocess.run(
                ['powershell', '-NoProfile', '-NonInteractive', '-Command',
                 f'(Get-CimInstance Win32_Process -Filter "ProcessId={int(pid)}").CommandLine'],
                capture_output=True, text=True, encoding='utf-8', timeout=20,
            )
        else:
            proc_cmdline = Path(f'/proc/{int(pid)}/cmdline')
            if proc_cmdline.exists():
                return proc_cmdline.read_bytes().replace(b'\0', b' ').decode('utf-8', 'replace').strip()
            result = subprocess.run(
                ['ps', '-p', str(int(pid)), '-o', 'command='],
                capture_output=True, text=True, encoding='utf-8', timeout=20,
            )
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def is_ours(pid: int, root: Path = ROOT, get_command_line=command_line) -> bool:
    """True only if ``pid`` is a uvicorn/streamlit process started from this repository."""
    text = get_command_line(pid).lower()
    if not text:
        return False
    repo = str(root).lower()
    repo_alt = repo.replace('\\', '/')
    return any(m in text for m in _MARKERS) and (repo in text or repo_alt in text.replace('\\', '/'))


def terminate(pid: int, run=subprocess.run, kill=os.kill) -> None:
    if sys.platform == 'win32':
        run(['taskkill', '/PID', str(int(pid)), '/T', '/F'], capture_output=True, check=False)
    else:
        kill(int(pid), signal.SIGTERM)


def status(root: Path = ROOT, get_command_line=command_line, out=print) -> int:
    services = read_pids(root)
    if not services:
        out('No services recorded by this launcher.')
        return 1
    running = 0
    for name, pid in services.items():
        if is_ours(pid, root, get_command_line):
            running += 1
            out(f'{name}: running (pid {pid})')
        else:
            out(f'{name}: not running (recorded pid {pid} is gone or is not ours)')
    return 0 if running else 1


def stop(root: Path = ROOT, get_command_line=command_line, terminator=terminate, out=print) -> int:
    services = read_pids(root)
    if not services:
        out('No services recorded by this launcher; nothing to stop.')
        return 0
    for name, pid in services.items():
        if is_ours(pid, root, get_command_line):
            terminator(pid)
            out(f'{name}: stopped (pid {pid})')
        else:
            out(f'{name}: pid {pid} is not a process this launcher started; left alone')
    try:
        pid_file(root).unlink()
    except OSError:
        pass
    return 0


def load_environment() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        raise SystemExit(
            'The python-dotenv package is missing: this is not the project environment.\n'
            'Run scripts/setup.py once, then start with the virtual-environment interpreter:\n'
            '  macOS / Linux:  .venv/bin/python scripts/start.py\n'
            '  Windows:        .venv\\Scripts\\python.exe scripts\\start.py'
        )
    load_dotenv(ROOT / '.env')


def web_ui_built(root: Path = ROOT) -> bool:
    """True when the committed web UI build is present (``web/dist/index.html``)."""
    return (root / 'web' / 'dist' / 'index.html').is_file()


def service_commands(backend_port: int, ui_port: int, legacy_ui: bool, python: str = sys.executable, root: Path = ROOT) -> dict:
    """The processes to start, by name. Streamlit is included only with ``legacy_ui``."""
    commands = {
        'backend': [python, '-m', 'uvicorn', 'main:app', '--app-dir', str(root / 'backend'), '--host', '127.0.0.1', '--port', str(backend_port)],
    }
    if legacy_ui:
        commands['streamlit'] = [python, '-m', 'streamlit', 'run', str(root / 'ui/app.py'), '--server.address', '127.0.0.1', '--server.port', str(ui_port), '--server.headless', 'true']
    return commands


def service_urls(backend_port: int, ui_port: int, legacy_ui: bool) -> list:
    """The lines ``start`` prints, the app first."""
    lines = [f'App: http://localhost:{backend_port}/app/']
    if legacy_ui:
        lines.append(f'Legacy UI (Streamlit): http://localhost:{ui_port}')
    lines.append(f'API: http://localhost:{backend_port}/docs')
    return lines


def start(legacy_ui: bool = False) -> None:
    load_environment()
    if not legacy_ui and not web_ui_built(ROOT):
        raise SystemExit(
            'The web UI build (web/dist) is missing from this checkout.\n'
            'Restore it with `git checkout -- web/dist`, rebuild it with `npm run build` in web/,\n'
            'or start the old Streamlit UI with `scripts/start.py --legacy-ui`.'
        )
    backend_port, ui_port = int(os.getenv('BACKEND_PORT', '8000')), int(os.getenv('UI_PORT', '8501'))
    ports = [backend_port, ui_port] if legacy_ui else [backend_port]
    for port in ports:
        with socket.socket() as connection:
            if connection.connect_ex(('127.0.0.1', port)) == 0:
                raise SystemExit(
                    f'Port {port} is already in use. Stop the existing service first '
                    f'(`{Path(sys.executable).name} scripts/start.py --stop` stops one this launcher started).'
                )
    logs = ROOT / '.runtime/logs'
    logs.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
    commands = service_commands(backend_port, ui_port, legacy_ui)
    processes = []
    handles = []
    try:
        for name, command in commands.items():
            handle = (logs / f'{name}.log').open('a', encoding='utf-8')
            handles.append(handle)
            processes.append(subprocess.Popen(command, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT, creationflags=flags))
        write_pids(ROOT, {name: process.pid for name, process in zip(commands, processes)})
        for line in service_urls(backend_port, ui_port, legacy_ui):
            print(line, flush=True)
        print('Keep this terminal open. Ctrl+C stops ' + ('both services.' if legacy_ui else 'the app.'), flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        raise SystemExit('A service stopped. Inspect .runtime/logs for the cause.')
    except KeyboardInterrupt:
        print('Stopping services.')
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        for handle in handles:
            handle.close()
        try:
            pid_file(ROOT).unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Start, inspect or stop the local services.')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--status', action='store_true', help='show whether the services this launcher started are running')
    group.add_argument('--stop', action='store_true', help='stop the services this launcher started')
    parser.add_argument('--legacy-ui', action='store_true', help='also start the old Streamlit UI (kept for one release)')
    args = parser.parse_args(argv)
    if args.legacy_ui and (args.status or args.stop):
        parser.error('--legacy-ui only applies when starting')
    if args.status:
        return status()
    if args.stop:
        return stop()
    start(legacy_ui=args.legacy_ui)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
