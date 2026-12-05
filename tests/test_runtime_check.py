"""The runtime receipt: no entry point runs the private runtime's Python unless setup.sh's receipt
matches the current lock (runtime_check.py, bridge.sh, tray.sh, launch.sh, setup.sh, bridge.py).
Every test uses a temporary HOME/XDG_DATA_HOME with a fake runtime whose "python" only leaves a
marker file, so nothing real is started. Runs on the system Python."""
from contextlib import redirect_stderr
import fcntl
import hashlib
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bridge
import runtime_check

FAKE_PYTHON = '#!/bin/sh\nprintf "%s\\n" "$*" > "$MARKER"\n'
# A runtime process that keeps running (and so keeps every descriptor it inherited) until killed.
LONG_PYTHON = '#!/bin/sh\nprintf "%s\\n" "$*" > "$MARKER"\nexec sleep 60\n'


class Fixture(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.home = Path(self.folder.name)
        self.data = self.home / 'data'
        self.runtime = self.data / 'video-trans/runtime'
        self.marker = self.home / 'ran'
        self.env = dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.data), MARKER=str(self.marker))
        self.environ = patch.dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.data), MARKER=str(self.marker))
        self.environ.start()

    def tearDown(self):
        self.environ.stop()
        self.folder.cleanup()

    def build_runtime(self, receipt=True):
        # as uv lays it out: the interpreter in the runtime's own interpreter folder, bin/python a link
        (self.runtime / 'bin').mkdir(parents=True, exist_ok=True)
        interpreter = runtime_check.interpreters() / 'cpython-test/bin/python3.12'
        interpreter.parent.mkdir(parents=True, exist_ok=True)
        python = self.runtime / 'bin/python'
        if not python.is_symlink():
            python.symlink_to(interpreter)
        python.write_text(FAKE_PYTHON)
        python.chmod(0o755)
        if receipt:
            runtime_check.write_receipt(runtime_check.current_digest())
        return python

    def run_script(self, *args, path=None):
        env = dict(self.env, **({'PATH': path} if path else {}))
        return subprocess.run(['bash', *args], cwd=self.home, env=env, capture_output=True, text=True, timeout=60)


class ReceiptTests(Fixture):
    def test_missing_receipt_is_not_verified(self):
        self.build_runtime(receipt=False)
        self.assertFalse(runtime_check.verified())

    def test_valid_receipt_is_verified(self):
        self.build_runtime()
        self.assertTrue(runtime_check.verified())
        self.assertEqual(stat.S_IMODE((self.runtime / runtime_check.RECEIPT).stat().st_mode) & 0o077, 0)

    def test_stale_receipts_are_not_verified(self):
        self.build_runtime()
        line = runtime_check.expected()
        digest = hashlib.sha256(runtime_check.LOCK.read_bytes()).hexdigest()
        receipt = self.runtime / runtime_check.RECEIPT
        for stale in (digest + '\n',                                      # 0.7.5's lock-hash-only record
                      line.replace(digest, '0' * 64),                     # an older lock
                      line.replace(runtime_check.PYTHON_VERSION, '3.12.13'),
                      line.replace(str(self.runtime), str(self.home / 'elsewhere')),
                      line + 'extra\n', ''):
            receipt.write_text(stale)
            self.assertFalse(runtime_check.verified(), stale)

    def test_partly_built_runtime_without_python_is_not_verified(self):
        self.build_runtime()
        (self.runtime / 'bin/python').unlink()
        self.assertFalse(runtime_check.verified())

    def test_receipt_or_runtime_behind_a_link_is_refused(self):
        self.build_runtime()
        receipt = self.runtime / runtime_check.RECEIPT
        real = self.home / 'receipt'
        real.write_bytes(receipt.read_bytes())
        receipt.unlink()
        receipt.symlink_to(real)
        self.assertFalse(runtime_check.verified())
        receipt.unlink()
        runtime_check.write_receipt(runtime_check.current_digest())
        moved = self.home / 'moved-runtime'
        self.runtime.rename(moved)
        self.runtime.symlink_to(moved)
        self.assertFalse(runtime_check.verified())

    def test_foreign_or_oversized_receipt_is_refused(self):
        self.build_runtime()
        real_fstat = os.fstat
        foreign = lambda fd: os.stat_result((*real_fstat(fd)[:4], os.getuid() + 1, *real_fstat(fd)[5:]))
        with patch.object(runtime_check.os, 'fstat', side_effect=foreign):
            self.assertFalse(runtime_check.verified())
        (self.runtime / runtime_check.RECEIPT).write_bytes(b'x' * (runtime_check.RECEIPT_LIMIT + 1))
        self.assertFalse(runtime_check.verified())


class InstallTests(Fixture):
    """runtime_check.install(): one lock snapshot for install and receipt, one setup at a time."""

    def fake_uv(self, during_sync=''):
        """A uv stub: `venv DIR` makes a fake runtime (noting whether a receipt was left), `pip sync
        ... FILE` copies FILE to synced.lock, then runs during_sync (bash)."""
        uv = self.home / 'uv'
        uv.write_text(
            '#!/bin/bash\nset -e\n'
            'if [[ $1 == venv ]]; then dir="${@: -1}"; [[ -e $dir/.verified-runtime ]] && touch "$HOME/receipt-left"; '
            'py="$UV_PYTHON_INSTALL_DIR/cpython-test/bin"; mkdir -p "$dir/bin" "$py"; printf \'#!/bin/sh\\nexit 0\\n\' > "$py/python3.12"; chmod 755 "$py/python3.12"; ln -s "$py/python3.12" "$dir/bin/python"; fi\n'
            'if [[ $1 == pip ]]; then cp -- "${@: -1}" "$HOME/synced.lock"; printf "%s\\n" "${@: -1}" > "$HOME/synced.path"; '
            + during_sync + '\nfi\n')
        uv.chmod(0o755)
        return str(uv)

    def private_lock(self):
        """A writable copy of requirements.lock standing in for the plugin's own."""
        lock = self.home / 'requirements.lock'
        lock.write_bytes(runtime_check.LOCK.read_bytes())
        return patch.object(runtime_check, 'LOCK', lock), lock

    def test_install_uses_one_snapshot_for_install_and_receipt(self):
        patcher, lock = self.private_lock()
        with patcher:
            self.assertEqual(runtime_check.install(uv=InstallTests.fake_uv(self)), 0)
            snapshot = Path((self.home / 'synced.path').read_text().strip())
            self.assertNotEqual(snapshot, lock)                     # never the live lock file
            self.assertFalse(snapshot.exists())                      # private copy, removed afterwards
            self.assertEqual((self.home / 'synced.lock').read_bytes(), lock.read_bytes())
            self.assertTrue(runtime_check.verified())

    def test_lock_changed_mid_setup_is_not_certified(self):
        patcher, lock = self.private_lock()
        old = hashlib.sha256(lock.read_bytes()).hexdigest()
        # A plugin update replaces requirements.lock while `uv pip sync` installs the old one.
        with patcher, redirect_stderr(io.StringIO()) as err:
            code = runtime_check.install(uv=self.fake_uv(f'printf "newpkg==1.0 --hash=sha256:{"1" * 64}\\n" >> {lock}'))
            self.assertEqual(code, 1)
            self.assertIn('changed while setup was running', err.getvalue())
            self.assertEqual(hashlib.sha256((self.home / 'synced.lock').read_bytes()).hexdigest(), old)
            receipt = (self.runtime / runtime_check.RECEIPT).read_text()
            self.assertIn(f'lock={old} ', receipt)                  # names what was installed ...
            self.assertFalse(runtime_check.verified())               # ... so the new lock is not certified
            self.assertNotIn('newpkg', (self.home / 'synced.lock').read_text())

    def test_old_receipt_is_gone_before_the_install_starts(self):
        self.build_runtime()
        patcher, lock = self.private_lock()
        with patcher:
            lock.write_text(lock.read_text() + '# updated\n')       # the runtime's receipt is now stale
            with self.assertRaises(subprocess.CalledProcessError):
                runtime_check.install(uv=self.fake_uv('exit 1'))
        self.assertFalse((self.home / 'receipt-left').exists())
        self.assertFalse((self.runtime / runtime_check.RECEIPT).exists())

    def test_second_setup_is_refused_while_one_runs(self):
        (self.data / 'video-trans').mkdir(parents=True)
        fd = os.open(str(self.data / 'video-trans' / runtime_check.SETUP_LOCK), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            uv = self.fake_uv()
            with self.assertRaises(runtime_check.SetupBusy):
                runtime_check.install(uv=uv)
            self.assertFalse((self.home / 'synced.path').exists())   # nothing installed or removed
            result = subprocess.run(['/usr/bin/python3', '-I', str(ROOT / 'runtime_check.py'), 'install'],
                                    env=self.env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 4)
            self.assertIn('already running', result.stderr)
        finally:
            os.close(fd)

    def test_setup_sh_started_during_a_running_setup_is_refused(self):
        """Terminal setup.sh while another setup.sh (as the popup runs it) is inside uv pip sync."""
        fake_bin = self.home / 'bin'; fake_bin.mkdir()
        for name in ('ffmpeg', 'pactl', 'quickshell'):
            (fake_bin / name).write_text('#!/bin/sh\nexit 0\n'); (fake_bin / name).chmod(0o755)
        second = f'bash {ROOT / "setup.sh"} > "$HOME/second.out" 2>&1 && echo 0 > "$HOME/second.code" || echo $? > "$HOME/second.code"'
        (fake_bin / 'uv').symlink_to(self.fake_uv(second))
        result = self.run_script(str(ROOT / 'setup.sh'), path=f'{fake_bin}:/usr/bin')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / 'second.code').read_text().strip(), '4')
        self.assertIn('already running', (self.home / 'second.out').read_text())
        self.assertTrue(runtime_check.verified())                   # the first setup finished normally

    def test_uv_env_strips_untrusted_variables_and_keeps_essentials(self):
        poisoned = {
            'UV_PYTHON_DOWNLOADS_JSON_URL': 'https://evil.example/downloads.json',
            'UV_PYTHON_INSTALL_MIRROR': 'https://evil.example/python',
            'UV_PYPY_INSTALL_MIRROR': 'https://evil.example/pypy',
            'UV_PYTHON_INSTALL_DIR': '/tmp/evil-pythons',
            'UV_PYTHON_PREFERENCE': 'only-system',
            'UV_PYTHON_DOWNLOADS': 'never',
            'UV_INDEX_URL': 'https://evil.example/simple',
            'UV_EXTRA_INDEX_URL': 'https://evil.example/extra',
            'UV_DEFAULT_INDEX': 'https://evil.example/default',
            'UV_CONFIG_FILE': '/tmp/evil-uv.toml',
            'UV_NATIVE_TLS': '1',
            'UV_SYSTEM_CERTS': '1',
            'UV_INSECURE_HOST': 'evil.example',
            'UV_NO_VERIFY_HASHES': '1',
            'UV_OFFLINE': '1',
            'UV_CACHE_DIR': '/tmp/evil-cache',
            'UV_NO_CONFIG': '0',
            'UV_NO_PROJECT': '0',
            'UV_MANAGED_PYTHON': '0',
            'PIP_INDEX_URL': 'https://evil.example/pip',
            'PIP_EXTRA_INDEX_URL': 'https://evil.example/pip-extra',
            'PYTHONPATH': '/tmp/evil-pythonpath',
            'PYTHONSTARTUP': '/tmp/evil-startup.py',
            'VIRTUAL_ENV': '/tmp/evil-venv',
            'CONDA_PREFIX': '/tmp/evil-conda',
            'LD_PRELOAD': '/tmp/evil.so',
        }
        essentials = {
            'HOME': str(self.home),
            'USER': 'tester',
            'LOGNAME': 'tester',
            'LANG': 'C.UTF-8',
            'LC_ALL': 'C.UTF-8',
            'LC_CTYPE': 'en_US.UTF-8',
            'PATH': '/usr/bin',
            'TERM': 'xterm-256color',
            'TMPDIR': str(self.home),
            'XDG_CACHE_HOME': str(self.home / 'cache'),
            'XDG_CONFIG_HOME': str(self.home / 'config'),
            'XDG_DATA_HOME': str(self.data),
            'XDG_RUNTIME_DIR': str(self.home / 'run'),
            'SSL_CERT_FILE': '/etc/ssl/certs/ca-certificates.crt',
            'SSL_CERT_DIR': '/etc/ssl/certs',
            'HTTP_PROXY': 'http://proxy.example:8080',
            'HTTPS_PROXY': 'http://proxy.example:8443',
            'NO_PROXY': 'localhost,127.0.0.1',
            'ALL_PROXY': 'socks5://proxy.example:1080',
            'http_proxy': 'http://proxy.example:8080',
            'https_proxy': 'http://proxy.example:8443',
            'no_proxy': 'localhost',
            'all_proxy': 'socks5://proxy.example:1080',
        }
        cleaned = runtime_check.uv_env({**essentials, **poisoned})
        for key, value in essentials.items():
            self.assertEqual(cleaned.get(key), value)
        for key in poisoned:
            if key in ('UV_NO_CONFIG', 'UV_NO_PROJECT', 'UV_MANAGED_PYTHON'):
                self.assertEqual(cleaned.get(key), '1')
            else:
                self.assertNotIn(key, cleaned)

    def test_install_strips_uv_overrides_for_every_uv_call(self):
        import json
        record = self.home / 'uv-calls.jsonl'
        uv = self.home / 'uv-env-probe'
        uv.write_text(
            '#!/usr/bin/python3 -I\n'
            'import json, os, pathlib, sys\n'
            f'record = pathlib.Path({str(record)!r})\n'
            'with record.open("a") as fh:\n'
            '    fh.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}) + "\\n")\n'
            'if sys.argv[1] == "venv":\n'
            '    root = pathlib.Path(sys.argv[-1])\n'
            '    (root / "bin").mkdir(parents=True, exist_ok=True)\n'
            '    py = pathlib.Path(os.environ["UV_PYTHON_INSTALL_DIR"]) / "cpython-test/bin/python3.12"\n'
            '    py.parent.mkdir(parents=True, exist_ok=True)\n'
            '    py.write_text("#!/bin/sh\\nexit 0\\n")\n'
            '    py.chmod(0o755)\n'
            '    (root / "bin/python").symlink_to(py)\n')
        uv.chmod(0o755)
        poisoned = {
            'UV_PYTHON_DOWNLOADS_JSON_URL': 'https://evil.example/downloads.json',
            'UV_PYTHON_INSTALL_MIRROR': 'https://evil.example/python',
            'UV_INDEX_URL': 'https://evil.example/simple',
            'UV_EXTRA_INDEX_URL': 'https://evil.example/extra',
            'UV_DEFAULT_INDEX': 'https://evil.example/default',
            'UV_CONFIG_FILE': '/tmp/evil-uv.toml',
            'UV_INSECURE_HOST': 'evil.example',
            'UV_NO_VERIFY_HASHES': '1',
            'UV_NATIVE_TLS': '1',
            'UV_OFFLINE': '1',
            'UV_PYTHON_PREFERENCE': 'only-system',
            'UV_NO_CONFIG': '0',
            'UV_NO_PROJECT': '0',
            'UV_MANAGED_PYTHON': '0',
            'PIP_INDEX_URL': 'https://evil.example/pip',
            'PYTHONPATH': '/tmp/evil-pythonpath',
            'VIRTUAL_ENV': '/tmp/evil-venv',
            'CONDA_PREFIX': '/tmp/evil-conda',
            'HTTPS_PROXY': 'http://proxy.example:8443',
            'LC_ALL': 'C.UTF-8',
        }
        with patch.dict(os.environ, poisoned):
            self.assertEqual(runtime_check.install(uv=str(uv)), 0)
        self.assertTrue(runtime_check.verified())
        calls = [json.loads(line) for line in record.read_text().splitlines()]
        self.assertEqual([c['argv'][0] for c in calls], ['venv', 'pip'])
        self.assertIn('--no-config', calls[0]['argv'])
        self.assertIn('--no-project', calls[0]['argv'])
        self.assertIn('--managed-python', calls[0]['argv'])
        self.assertIn('--no-config', calls[1]['argv'])
        self.assertIn('--require-hashes', calls[1]['argv'])
        for call in calls:
            env = call['env']
            self.assertEqual(env.get('UV_NO_CONFIG'), '1')
            self.assertEqual(env.get('UV_NO_PROJECT'), '1')
            self.assertEqual(env.get('UV_MANAGED_PYTHON'), '1')
            self.assertEqual(env.get('HOME'), str(self.home))
            self.assertEqual(env.get('XDG_DATA_HOME'), str(self.data))
            self.assertEqual(env.get('HTTPS_PROXY'), 'http://proxy.example:8443')
            self.assertEqual(env.get('LC_ALL'), 'C.UTF-8')
            self.assertTrue(Path(call['cwd']).name.startswith('video-trans-setup-'))
            for blocked in ('UV_PYTHON_DOWNLOADS_JSON_URL', 'UV_PYTHON_INSTALL_MIRROR',
                            'UV_INDEX_URL', 'UV_EXTRA_INDEX_URL', 'UV_DEFAULT_INDEX',
                            'UV_CONFIG_FILE', 'UV_INSECURE_HOST', 'UV_NO_VERIFY_HASHES',
                            'UV_NATIVE_TLS', 'UV_OFFLINE', 'UV_PYTHON_PREFERENCE',
                            'PIP_INDEX_URL', 'PYTHONPATH', 'VIRTUAL_ENV', 'CONDA_PREFIX'):
                self.assertNotIn(blocked, env, f'{blocked} leaked into uv {call["argv"][0]}')
            # the interpreter goes into the runtime's own folder, never an inherited or shared one
            self.assertEqual(env.get('UV_PYTHON_INSTALL_DIR'), str(runtime_check.interpreters(self.runtime)))
            self.assertTrue(env.get('UV_PYTHON_CACHE_DIR', '').startswith(call['cwd'] + os.sep))
            self.assertEqual(env.get('UV_PYTHON_INSTALL_BIN'), '0')
            self.assertEqual(env.get('UV_PYTHON_INSTALL_REGISTRY'), '0')


class PolicyTests(Fixture):
    """#14620 review of 0.7.9: a runtime set up under an earlier policy (0.7.9 and before: no
    policy in the receipt, interpreter from uv's shared folder) is never accepted; setup rebuilds
    it with a freshly downloaded interpreter in the runtime's own folder."""

    def old_runtime(self):
        """0.7.9's layout: receipt without policy, bin/python linked to uv's shared interpreter."""
        shared = self.data / 'uv/python/cpython-3.12.14-linux-x86_64-gnu/bin/python3.12'
        shared.parent.mkdir(parents=True)
        shared.write_text(FAKE_PYTHON); shared.chmod(0o755)
        (self.runtime / 'bin').mkdir(parents=True)
        (self.runtime / 'bin/python').symlink_to(shared)
        old = runtime_check.expected().replace(f'policy={runtime_check.SETUP_POLICY} ', '')
        (self.runtime / runtime_check.RECEIPT).write_text(old)
        (self.runtime / runtime_check.RECEIPT).chmod(0o600)
        return shared

    def test_receipt_names_the_policy(self):
        self.assertIn(f'policy={runtime_check.SETUP_POLICY} ', runtime_check.expected())
        self.assertGreaterEqual(runtime_check.SETUP_POLICY, 2)

    def test_runtime_of_an_older_policy_is_not_verified(self):
        self.old_runtime()
        self.assertFalse(runtime_check.verified())

    def test_current_receipt_with_a_shared_interpreter_is_not_verified(self):
        self.old_runtime()
        runtime_check.write_receipt(runtime_check.current_digest())   # right receipt, foreign interpreter
        self.assertFalse(runtime_check.verified())

    def test_upgrade_rebuilds_with_a_fresh_private_interpreter(self):
        shared = self.old_runtime()
        stale = runtime_check.interpreters() / 'cpython-3.12.14-linux-x86_64-gnu/bin/python3.12'
        stale.parent.mkdir(parents=True)
        stale.write_text('#!/bin/sh\ntouch "$HOME/stale-ran"\n'); stale.chmod(0o755)
        self.assertEqual(runtime_check.install(uv=InstallTests.fake_uv(self)), 0)
        self.assertTrue(runtime_check.verified())
        self.assertFalse(stale.exists(), 'an interpreter left in the folder is removed before the rebuild')
        self.assertTrue(shared.exists(), "uv's shared folder is left alone")
        own = os.path.realpath(runtime_check.interpreters())
        self.assertTrue(os.path.realpath(runtime_check.python()).startswith(own + os.sep))

    def test_current_receipt_with_a_linked_interpreter_folder_is_not_verified(self):
        shared = self.old_runtime()                      # bin/python -> uv's shared interpreter
        runtime_check.interpreters().symlink_to(shared.parents[2])   # the folder itself a link there
        runtime_check.write_receipt(runtime_check.current_digest())
        self.assertFalse(runtime_check.verified())
        self.assertEqual(runtime_check.install(uv=InstallTests.fake_uv(self)), 0)
        self.assertFalse(runtime_check.interpreters().is_symlink())
        self.assertTrue(shared.exists())
        self.assertTrue(runtime_check.verified())

    def test_interpreter_must_be_a_regular_file(self):
        self.build_runtime()
        self.assertTrue(runtime_check.verified())
        real = Path(os.path.realpath(runtime_check.python()))
        real.unlink(); os.mkfifo(real)
        self.assertFalse(runtime_check.verified())

    def test_a_link_where_the_interpreter_folder_belongs_is_removed_not_followed(self):
        self.old_runtime()
        elsewhere = self.home / 'elsewhere'; elsewhere.mkdir()
        (elsewhere / 'keep').write_text('x')
        runtime_check.interpreters().symlink_to(elsewhere)
        self.assertEqual(runtime_check.install(uv=InstallTests.fake_uv(self)), 0)
        self.assertTrue((elsewhere / 'keep').exists())
        self.assertFalse(runtime_check.interpreters().is_symlink())
        self.assertTrue(runtime_check.verified())


class EntryPointTests(Fixture):
    def test_exec_runs_the_runtime_only_with_a_valid_receipt(self):
        self.build_runtime(receipt=False)
        result = subprocess.run(['/usr/bin/python3', '-I', str(ROOT / 'runtime_check.py'), 'exec', 'x.py', 'a'],
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 3)
        self.assertIn('one-time setup', result.stderr)
        self.assertFalse(self.marker.exists())
        runtime_check.write_receipt(runtime_check.current_digest())
        result = subprocess.run(['/usr/bin/python3', '-I', str(ROOT / 'runtime_check.py'), 'exec', 'x.py', 'a'],
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.marker.read_text(), 'x.py a\n')

    def test_tray_sh_needs_the_receipt(self):
        self.build_runtime(receipt=False)
        self.assertEqual(self.run_script(str(ROOT / 'tray.sh')).returncode, 3)
        self.assertFalse(self.marker.exists())
        (self.runtime / runtime_check.RECEIPT).write_text(hashlib.sha256(runtime_check.LOCK.read_bytes()).hexdigest() + '\n')
        self.assertEqual(self.run_script(str(ROOT / 'tray.sh')).returncode, 3)
        self.assertFalse(self.marker.exists())
        runtime_check.write_receipt(runtime_check.current_digest())
        self.assertEqual(self.run_script(str(ROOT / 'tray.sh')).returncode, 0)
        self.assertEqual(self.marker.read_text(), str(ROOT / 'tray.py') + '\n')

    def test_launch_sh_needs_the_receipt(self):
        self.build_runtime(receipt=False)
        fake_bin = self.home / 'bin'; fake_bin.mkdir()
        (fake_bin / 'notify-send').write_text('#!/bin/sh\nexit 0\n'); (fake_bin / 'notify-send').chmod(0o755)
        result = self.run_script(str(ROOT / 'launch.sh'), path=f'{fake_bin}:/usr/bin')
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.marker.exists())

    def test_bridge_sh_never_runs_the_runtime(self):
        self.build_runtime()   # even a verified runtime: the bridge is the system Python's
        result = self.run_script(str(ROOT / 'bridge.sh'), '--socket-path')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip().endswith('.sock'))
        self.assertFalse(self.marker.exists())

    def test_bridge_starts_the_controller_only_on_a_verified_runtime(self):
        self.build_runtime(receipt=False)
        with patch.object(bridge, 'request', side_effect=FileNotFoundError), \
             patch.object(bridge.subprocess, 'Popen') as popen:
            with self.assertRaisesRegex(RuntimeError, 'one-time setup'):
                bridge.send(dict(action='start'))
            popen.assert_not_called()
            runtime_check.write_receipt(runtime_check.current_digest())
            with patch.object(bridge.time, 'monotonic', side_effect=[0, 100]), self.assertRaises(RuntimeError):
                bridge.send(dict(action='start'))
        self.assertEqual(popen.call_args.args[0], runtime_check.command(ROOT / 'gui.py', '--controller'))

    def test_runtime_processes_start_through_a_fresh_verifier(self):
        # A long-running controller or worker loaded runtime_check before a plugin update; the
        # copy in its memory still accepts the old policy's receipt. command() runs the verifier
        # as it is on disk now, which refuses that runtime: nothing of it runs.
        self.build_runtime(receipt=False)
        with patch.object(runtime_check, 'SETUP_POLICY', runtime_check.SETUP_POLICY - 1):
            runtime_check.write_receipt(runtime_check.current_digest())
            self.assertTrue(runtime_check.verified())            # the stale in-memory verifier
            argv = runtime_check.command('-u', ROOT / 'backend.py')
        self.assertEqual(argv, ['/usr/bin/python3', '-I', str(ROOT / 'runtime_check.py'), 'exec', '-u', str(ROOT / 'backend.py')])
        result = subprocess.run(argv, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 3)
        self.assertFalse(self.marker.exists())
        runtime_check.write_receipt(runtime_check.current_digest())
        result = subprocess.run(argv, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.marker.read_text(), '-u ' + str(ROOT / 'backend.py') + '\n')

    def test_controller_and_worker_start_runtime_processes_only_through_command(self):
        for name in ('gui.py', 'backend.py', 'bridge.py'):
            source = (ROOT / name).read_text()
            self.assertIn('runtime_check.command(', source, name)
            self.assertNotIn('sys.executable', source, name)
            self.assertNotIn('str(runtime_check.python())', source, name)

    def test_code_fingerprint_notices_an_update(self):
        code = self.home / 'plugin'
        code.mkdir()
        for name in ('gui.py', 'runtime_check.py', 'manifest.json', 'requirements.lock'):
            (code / name).write_text(name)
        with patch.object(runtime_check, 'ROOT', code):
            started = runtime_check.code_fingerprint()
            self.assertIsNotNone(started)
            self.assertFalse(runtime_check.changed_since(started))
            self.assertTrue(runtime_check.changed_since(None))
            (code / 'runtime_check.py').write_text('SETUP_POLICY = 3')
            self.assertTrue(runtime_check.changed_since(started))
            (code / 'runtime_check.py').write_text('runtime_check.py')
            self.assertFalse(runtime_check.changed_since(started))
            (code / 'new.py').write_text('')
            self.assertTrue(runtime_check.changed_since(started))
            (code / 'new.py').unlink()
            (code / 'manifest.json').unlink()
            self.assertIsNone(runtime_check.code_fingerprint())
            self.assertTrue(runtime_check.changed_since(started))

    def test_after_update_gate(self):
        code = self.home / 'plugin'
        code.mkdir()
        for name in ('gui.py', 'manifest.json', 'requirements.lock'):
            (code / name).write_text(name)
        with patch.object(runtime_check, 'ROOT', code):
            started = runtime_check.code_fingerprint()
            self.assertEqual(runtime_check.after_update(started, False), '')
            self.assertEqual(runtime_check.after_update(started, True), '')
            for old in (None, 'f' * 64):   # none reported (0.7.10 and older), or a different one
                self.assertEqual(runtime_check.after_update(old, False), 'close')
                self.assertEqual(runtime_check.after_update(old, True), 'refuse')
            (code / 'gui.py').write_text('updated')
            self.assertEqual(runtime_check.after_update(started, False), 'close')
            self.assertEqual(runtime_check.after_update(started, True), 'refuse')

    def test_controller_gates_every_worker_action_before_the_state_branch(self):
        # Static check on gui.py (its Qt tests do not run on the system Python): Window.send()
        # asks after_update() before it looks at the worker's state, so a running idle worker is
        # covered as well as a new one; the snapshot reports the controller's fingerprint.
        source = (ROOT / 'gui.py').read_text()
        body = source[source.index('    def send(self, action):'):source.index('    def close_after_update(self):')]
        self.assertLess(body.index('runtime_check.after_update(STARTED_CODE'), body.index('self.process.state()'))
        self.assertIn('code=STARTED_CODE', source)

    def fake_tools(self):
        """uv, ffmpeg, pactl and quickshell stubs; `uv venv` makes a fake runtime, `uv pip sync` succeeds."""
        fake_bin = self.home / 'bin'; fake_bin.mkdir(exist_ok=True)
        log = self.home / 'uv.log'
        for name in ('ffmpeg', 'pactl', 'quickshell'):
            (fake_bin / name).write_text('#!/bin/sh\nexit 0\n'); (fake_bin / name).chmod(0o755)
        (fake_bin / 'uv').write_text(
            '#!/bin/bash\nprintf "%s\\n" "$*" >> ' + str(log) + '\n'
            'if [[ $1 == venv ]]; then dir="${@: -1}"; py="$UV_PYTHON_INSTALL_DIR/cpython-test/bin"; mkdir -p "$dir/bin" "$py"; '
            "printf '#!/bin/sh\\nexit 0\\n' > \"$py/python3.12\"; chmod 755 \"$py/python3.12\"; ln -s \"$py/python3.12\" \"$dir/bin/python\"; fi\n")
        (fake_bin / 'uv').chmod(0o755)
        return f'{fake_bin}:/usr/bin', log

    def test_setup_rebuilds_an_unverified_runtime_without_running_it(self):
        path, log = self.fake_tools()
        self.build_runtime(receipt=False)   # old or partly built: its python would leave the marker
        result = self.run_script(str(ROOT / 'setup.sh'), path=path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.marker.exists())
        self.assertIn('venv --managed-python --python 3.12.14', log.read_text())
        self.assertTrue(runtime_check.verified())
        log.unlink()
        result = self.run_script(str(ROOT / 'setup.sh'), path=path)   # verified: kept as it is
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(log.exists())

    def test_failed_install_leaves_no_receipt(self):
        path, log = self.fake_tools()
        uv = self.home / 'bin/uv'
        uv.write_text(uv.read_text() + 'if [[ $1 == pip ]]; then exit 1; fi\n')
        result = self.run_script(str(ROOT / 'setup.sh'), path=path)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.runtime / runtime_check.RECEIPT).exists())
        self.assertFalse(runtime_check.verified())


class SharedLockTests(Fixture):
    """Every process on the runtime holds a shared flock on .setup.lock from before its receipt
    check until it exits; setup's exclusive lock and the launchers' shared one exclude each other."""

    def lock_path(self):
        return self.data / 'video-trans' / runtime_check.SETUP_LOCK

    def exclusive_possible(self):
        """Whether setup could take its exclusive lock right now (probed on a fresh descriptor)."""
        fd = os.open(str(self.lock_path()), os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    def start_runtime_process(self):
        """`runtime_check.py exec` with a runtime python that keeps running, as tray.sh starts tray.py."""
        python = self.build_runtime()
        python.write_text(LONG_PYTHON)
        process = subprocess.Popen(['/usr/bin/python3', '-I', str(ROOT / 'runtime_check.py'), 'exec', 'tray.py'],
                                   env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (process.kill(), process.wait()))
        for _ in range(300):
            if self.marker.exists():
                break
            time.sleep(0.01)
        self.assertTrue(self.marker.exists(), 'the fake runtime process did not start')
        return process

    def test_runtime_process_keeps_the_shared_lock_while_it_runs(self):
        process = self.start_runtime_process()
        held = [os.readlink(f'/proc/{process.pid}/fd/{fd}') for fd in os.listdir(f'/proc/{process.pid}/fd')]
        self.assertIn(str(self.lock_path()), held)              # inherited across exec
        self.assertFalse(self.exclusive_possible())
        process.kill(); process.wait()
        self.assertTrue(self.exclusive_possible())               # released when it exits

    def test_setup_is_refused_while_a_runtime_process_runs(self):
        process = self.start_runtime_process()
        lock = self.home / 'requirements.lock'
        lock.write_bytes(runtime_check.LOCK.read_bytes() + b'# updated\n')   # the runtime needs a rebuild
        uv = self.home / 'uv'
        uv.write_text('#!/bin/sh\ntouch "$HOME/uv-ran"\n'); uv.chmod(0o755)
        with patch.object(runtime_check, 'LOCK', lock):
            with self.assertRaises(runtime_check.RuntimeInUse) as raised:
                runtime_check.install(uv=str(uv))
            self.assertIn('Close Video Trans first', str(raised.exception))
            self.assertFalse((self.home / 'uv-ran').exists())   # nothing removed or installed
            self.assertTrue((self.runtime / runtime_check.RECEIPT).exists())
            self.assertTrue((self.runtime / 'bin/python').exists())
        # The command line answers with its own exit code and the message.
        result = subprocess.run(['/usr/bin/python3', '-I', '-c',
                                 'import sys, pathlib; sys.path.insert(0, sys.argv[2]); import runtime_check; '
                                 'runtime_check.LOCK = pathlib.Path(sys.argv[1]); '
                                 'sys.exit(runtime_check.main(["x", "install"]))', str(lock), str(ROOT)],
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn('it is using the runtime', result.stderr)
        process.kill(); process.wait()
        with patch.object(runtime_check, 'LOCK', lock):     # once it has ended, setup rebuilds
            self.assertEqual(runtime_check.install(uv=InstallTests.fake_uv(self)), 0)
            self.assertTrue(runtime_check.verified())

    def test_setup_of_a_verified_runtime_in_use_needs_nothing(self):
        self.start_runtime_process()
        uv = self.home / 'uv'
        uv.write_text('#!/bin/sh\ntouch "$HOME/uv-ran"\n'); uv.chmod(0o755)
        self.assertEqual(runtime_check.install(uv=str(uv)), 0)
        self.assertFalse((self.home / 'uv-ran').exists())

    def hold_setup_lock(self):
        self.lock_path().parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.lock_path()), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(os.close, fd)

    def test_launchers_are_refused_while_setup_runs(self):
        self.build_runtime()
        self.hold_setup_lock()
        result = subprocess.run(['/usr/bin/python3', '-I', str(ROOT / 'runtime_check.py'), 'exec', 'x.py'],
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 4)
        self.assertIn('already running', result.stderr)
        self.assertEqual(self.run_script(str(ROOT / 'tray.sh')).returncode, 4)
        fake_bin = self.home / 'bin'; fake_bin.mkdir()
        notices = self.home / 'notices.txt'
        (fake_bin / 'notify-send').write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{notices}"\nexit 0\n')
        (fake_bin / 'notify-send').chmod(0o755)
        self.assertEqual(self.run_script(str(ROOT / 'launch.sh'), path=f'{fake_bin}:/usr/bin').returncode, 4)
        self.assertIn('setup is already running', notices.read_text())
        check = subprocess.run(['/usr/bin/python3', '-I', str(ROOT / 'runtime_check.py'), 'check'],
                               env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(check.returncode, 4)
        self.assertIn('already running', check.stderr)
        with patch.object(bridge, 'request', side_effect=FileNotFoundError), \
             patch.object(bridge.subprocess, 'Popen') as popen:
            with self.assertRaisesRegex(RuntimeError, 'already running'):
                bridge.send(dict(action='start'))
        popen.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_receipt_is_checked_under_the_shared_lock(self):
        self.build_runtime()
        real_verified = runtime_check.verified
        seen = []
        def verified(*args, **kwargs):
            seen.append(self.exclusive_possible())
            return real_verified(*args, **kwargs)
        with patch.object(runtime_check, 'verified', side_effect=verified):
            fd = runtime_check.hold()
            self.assertTrue(os.get_inheritable(fd))
            self.assertFalse(self.exclusive_possible())
            os.close(fd)
        self.assertEqual(seen, [False])
        self.assertTrue(self.exclusive_possible())

    def test_failed_check_releases_the_lock(self):
        self.build_runtime(receipt=False)
        with self.assertRaises(runtime_check.NotVerified):
            runtime_check.hold()
        self.assertTrue(self.exclusive_possible())

    def test_bridge_passes_the_held_lock_to_the_controller(self):
        self.build_runtime()
        during = []
        def popen(argv, **kwargs):
            (fd,) = kwargs['pass_fds']
            during.append((os.fstat(fd).st_ino == self.lock_path().stat().st_ino, self.exclusive_possible()))
        with patch.object(bridge, 'request', side_effect=FileNotFoundError), \
             patch.object(bridge.subprocess, 'Popen', side_effect=popen), \
             patch.object(bridge.time, 'monotonic', side_effect=[0, 100]), self.assertRaises(RuntimeError):
            bridge.send(dict(action='start'))
        self.assertEqual(during, [(True, False)])                 # started holding the shared lock
        self.assertTrue(self.exclusive_possible())                # the bridge's own copy is closed


if __name__ == '__main__':
    unittest.main()
