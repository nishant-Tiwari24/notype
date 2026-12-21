#!/usr/bin/env python3
"""Isolated GTK tests on X11 or a real private Wayland protocol connection."""
import argparse
from contextlib import suppress
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import time

parser = argparse.ArgumentParser()
parser.add_argument('--backend', choices=['x11', 'wayland'], default='x11')
parser.add_argument('--native-insertion', action='store_true', help='Test a separate GTK target using a private real AT-SPI bus')
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='notype-ui-') as scratch:
    env = os.environ.copy()
    for key in ['WAYLAND_DISPLAY', 'DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'DBUS_STARTER_ADDRESS', 'DBUS_STARTER_BUS_TYPE']:
        env.pop(key, None)
    env.update(GDK_BACKEND=args.backend, GTK_A11Y='atspi' if args.native_insertion else 'none', NOTYPE_UI_TEST='1',
               XDG_RUNTIME_DIR=scratch, XDG_CONFIG_HOME=scratch+'/config',
               XDG_DATA_HOME=scratch+'/data', GIO_USE_VFS='local',
               GSETTINGS_BACKEND='memory', GSK_RENDERER='cairo')
    command = ['dbus-run-session', '--config-file='+str(root/'tests/session-bus.conf'), '--',
        'cargo', 'test', '--locked', '--offline', '--manifest-path', str(root/'Cargo.toml'),
        *(['--test', 'native_insertion'] if args.native_insertion else ['--bin', 'notype-linux']), '--', '--ignored', '--test-threads=1']
    compositor = None
    with open(Path(scratch)/'weston.log', 'w+') as log:
        try:
            if args.backend == 'wayland':
                compositor_command = ['weston', '--backend=headless', '--renderer=pixman',
                    '--shell=kiosk-shell.so', '--socket=notype-test', '--idle-time=0', '--no-config']
                if args.native_insertion:
                    # Headless Weston has no keyboard seat. Nest Weston inside
                    # a private Xvfb to supply one; the GTK client still connects
                    # exclusively over Wayland. xdotool is only a test fixture.
                    compositor_command = ['xvfb-run', '-a', sys.executable, str(root/'tests/nested_weston.py')]
                    modules = env.get('WESTON_MODULE_MAP', '')
                    for item in modules.split(';'):
                        if item.startswith('headless-backend.so='):
                            x11 = Path(item.split('=', 1)[1]).with_name('x11-backend.so')
                            env['WESTON_MODULE_MAP'] = modules+';x11-backend.so='+str(x11)
                compositor = subprocess.Popen(compositor_command,
                    env=env, stdout=log, stderr=log, start_new_session=True)
                deadline = time.monotonic()+10
                while not (Path(scratch)/'notype-test').exists():
                    if compositor.poll() is not None or time.monotonic() >= deadline:
                        log.seek(0)
                        raise SystemExit('Private Weston failed to start:\n'+log.read())
                    time.sleep(.05)
                env['WAYLAND_DISPLAY'] = 'notype-test'
            else:
                command = ['xvfb-run', '-a']+command
            process = subprocess.Popen(command, env=env, start_new_session=True)
            try:
                code = process.wait(timeout=180)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise SystemExit("Private UI test timed out")
            finally:
                # Also reap private accessibility helpers after a normal run.
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGTERM)
        finally:
            if compositor is not None:
                with suppress(ProcessLookupError):
                    os.killpg(compositor.pid, signal.SIGTERM)
                try:
                    compositor.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    with suppress(ProcessLookupError):
                        os.killpg(compositor.pid, signal.SIGKILL)
                    compositor.wait()
    raise SystemExit(code)
