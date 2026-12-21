#!/usr/bin/env python3
"""Real Secret Service protocol against a disposable, synthetic private keyring."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def inside():
    if os.environ.get('NOTYPE_SECRET_TEST') != '1':
        raise SystemExit('Use the outer isolated test runner')
    scratch = Path(os.environ['XDG_RUNTIME_DIR'])
    if not scratch.name.startswith('notype-secret-test-'):
        raise SystemExit('Private runtime directory is required')
    daemon = subprocess.Popen([
        'gnome-keyring-daemon', '--foreground', '--unlock', '--components=secrets',
        '--control-directory=' + str(scratch / 'keyring-control'),
    ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        daemon.stdin.write(b'notype-synthetic-test-password')
        daemon.stdin.close()
        return subprocess.run([
            'cargo', 'test', '--locked', '--offline', '--manifest-path', str(ROOT / 'Cargo.toml'),
            '--test', 'secret_service', '--', '--ignored', '--test-threads=1',
        ], check=False).returncode
    finally:
        daemon.terminate()
        try:
            daemon.wait(timeout=5)
        except subprocess.TimeoutExpired:
            daemon.kill()
            daemon.wait()


def main():
    if sys.argv[1:] == ['--inside']:
        return inside()
    with tempfile.TemporaryDirectory(prefix='notype-secret-test-') as scratch:
        env = os.environ.copy()
        for key in list(env):
            if key.startswith('DBUS_') or key.startswith('GNOME_KEYRING_') or key in ['WAYLAND_DISPLAY', 'DISPLAY']:
                env.pop(key, None)
        env.update(NOTYPE_SECRET_TEST='1', XDG_RUNTIME_DIR=scratch,
                   XDG_CONFIG_HOME=scratch+'/config', XDG_DATA_HOME=scratch+'/data',
                   XDG_CACHE_HOME=scratch+'/cache', XDG_STATE_HOME=scratch+'/state')
        process = subprocess.Popen([
            'dbus-run-session', '--config-file='+str(ROOT / 'tests/session-bus.conf'), '--',
            sys.executable, str(Path(__file__).resolve()), '--inside',
        ], env=env, start_new_session=True)
        try:
            return process.wait(timeout=120)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise SystemExit('Private Secret Service check timed out')


if __name__ == '__main__':
    raise SystemExit(main())
