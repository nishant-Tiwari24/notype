#!/usr/bin/env python3
"""AT-SPI and tray protocol tests; no real desktop activation or user data."""
import os
from pathlib import Path
import signal
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='notype-desktop-') as scratch:
    env = os.environ.copy()
    for key in ['WAYLAND_DISPLAY', 'DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'DBUS_STARTER_ADDRESS', 'DBUS_STARTER_BUS_TYPE']:
        env.pop(key, None)
    env.update(NOTYPE_DESKTOP_TEST='1', XDG_RUNTIME_DIR=scratch,
               XDG_CONFIG_HOME=scratch+'/config', XDG_DATA_HOME=scratch+'/data')
    process = subprocess.Popen(['dbus-run-session', '--config-file='+str(root/'tests/session-bus.conf'), '--',
        'cargo', 'test', '--offline', '--manifest-path', str(root/'Cargo.toml'), '--test', 'insertion', '--test', 'tray', '--', '--ignored', '--test-threads=1'], env=env, start_new_session=True)
    try:
        code = process.wait(timeout=180)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        raise SystemExit('Private desktop test timed out')
    raise SystemExit(code)
