#!/usr/bin/env python3
"""Test-only keyboard seat for private Wayland. Must run inside xvfb-run."""
import os
import subprocess
import time

assert os.environ.get('NOTYPE_UI_TEST') == '1'
assert os.environ.get('GDK_BACKEND') == 'wayland'
assert os.environ.get('XAUTHORITY', '').startswith('/tmp/xvfb-run.')
process = subprocess.Popen(['weston', '--backend=x11', '--renderer=pixman',
    '--shell=kiosk-shell.so', '--socket=notype-test', '--idle-time=0', '--no-config'])
try:
    deadline = time.monotonic()+8
    while time.monotonic() < deadline:
        found = subprocess.run(['xdotool', 'search', '--onlyvisible', '--name', 'Weston'], capture_output=True, text=True)
        if found.returncode == 0 and found.stdout.strip():
            window = found.stdout.splitlines()[0]
            subprocess.run(['xdotool', 'windowfocus', '--sync', window], check=True)
            subprocess.run(['xdotool', 'mousemove', '--window', window, '100', '100'], check=True)
            break
        if process.poll() is not None:
            raise SystemExit('Nested Weston exited')
        time.sleep(.05)
    else:
        raise SystemExit('Private Weston window did not appear')
    raise SystemExit(process.wait())
finally:
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=5)
