from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import os
import socket
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge
import core


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.config = patch.object(core, 'CONFIG', Path(self.directory.name))
        self.config.start()
        self.offline = patch.object(bridge, 'offline_state', return_value=dict(status='Ready'))
        self.offline.start()

    def tearDown(self):
        self.offline.stop()
        self.config.stop()
        self.directory.cleanup()

    def test_lifecycle_actions_reach_controller(self):
        with patch.object(bridge, 'send', return_value=dict(status='Listening')) as send:
            for name in ('toggle', 'start', 'stop', 'show', 'clear', 'download', 'cancel-download', 'models', 'suggest'):
                bridge.command([name])
                send.assert_called_with(dict(action=name))
            bridge.command(['status'])
            send.assert_called_with(dict(action='state'))

    def test_offline_actions_never_start_controller(self):
        with patch.object(bridge, 'request', side_effect=FileNotFoundError), patch.object(bridge.subprocess, 'Popen') as popen:
            for name in ('stop', 'clear', 'cancel-download', 'status'):
                bridge.command([name])
        popen.assert_not_called()

    def controller(self, **state):
        """A running controller answering 'state' with STATE; records every request it gets."""
        sent = []
        def request(payload):
            sent.append(payload)
            return dict(state) if payload['action'] == 'state' else dict(status='ok')
        return sent, patch.object(bridge, 'request', side_effect=request)

    def test_work_goes_only_to_a_controller_of_the_installed_code(self):
        import runtime_check
        current = runtime_check.code_fingerprint()
        sent, requests = self.controller(code=current, running=False)
        with requests, patch.object(bridge.subprocess, 'Popen') as popen:
            bridge.send(dict(action='models'))
        self.assertEqual(sent, [dict(action='state'), dict(action='models')])
        popen.assert_not_called()
        for stale in (dict(), dict(code='f' * 64), dict(code=None)):   # 0.7.10 reports none
            for action in ('start', 'models', 'suggest', 'download', 'outputs', 'show', 'configure'):
                with self.subTest(stale=stale, action=action):
                    sent, requests = self.controller(running=False, **stale)
                    with requests, self.assertRaisesRegex(RuntimeError, 'closing now'):
                        bridge.send(dict(action=action))
                    self.assertEqual(sent, [dict(action='state'), dict(action='close')])   # idle: closed
                    sent, requests = self.controller(running=True, **stale)
                    with requests, self.assertRaisesRegex(RuntimeError, 'stop captions or cancel'):
                        bridge.send(dict(action=action))
                    self.assertEqual(sent, [dict(action='state')])                          # busy: refused

    def test_toggle_on_an_outdated_controller_only_stops(self):
        for state in (dict(running=True), dict(downloading=True), dict(overlay=True)):
            sent, requests = self.controller(code='f' * 64, **state)
            with requests:
                bridge.send(dict(action='toggle'))
            self.assertEqual(sent, [dict(action='state'), dict(action='stop')])
        sent, requests = self.controller(code='f' * 64)
        with requests, self.assertRaisesRegex(RuntimeError, 'closing now'):
            bridge.send(dict(action='toggle'))
        self.assertEqual(sent, [dict(action='state'), dict(action='close')])

    def test_teardown_reaches_any_controller(self):
        for action in ('state', 'release', 'stop', 'close', 'clear', 'cancel-download'):
            sent, requests = self.controller(running=True)   # no fingerprint: an old controller
            with requests:
                bridge.send(dict(action=action))
            self.assertEqual(sent, [dict(action=action)])

    def test_settings_saved_without_running_controller(self):
        with patch.object(bridge, 'request', side_effect=FileNotFoundError):
            bridge.command(['target', 'french'])
            bridge.command(['input', 'microphone'])
            bridge.command(['follow', 'off'])
        settings = core.load_settings()
        self.assertEqual((settings['target'], settings['audio_input'], settings['auto_scroll']),
                         ('French', 'Microphone', False))

    def test_text_color_toggles_and_validates(self):
        for current, expected in (('black', 'white'), ('white', 'black'), ('theme', 'black')):
            with patch.object(bridge, 'send', return_value=dict(settings=dict(text_color=current))), \
                 patch.object(bridge, 'change_setting', return_value={}) as change:
                bridge.command(['text-color'])
            change.assert_called_once_with('text_color', expected)
        with patch.object(bridge, 'request', side_effect=FileNotFoundError):
            bridge.command(['text-color', 'white'])
        self.assertEqual(core.load_settings()['text_color'], 'white')
        for bad in ('red', '#12345', '#gggggg', '<b>'):
            with self.assertRaises(ValueError):
                bridge.command(['text-color', bad])
        with patch.object(bridge, 'change_setting', return_value={}) as change:
            bridge.command(['text-color', '#ABCDEF'])
        change.assert_called_once_with('text_color', '#abcdef')
        for current, expected in (('auto', 'theme'), ('black', 'auto'), ('#123456', 'auto')):
            with patch.object(bridge, 'send', return_value=dict(settings=dict(text_color=current))), \
                 patch.object(bridge, 'change_setting', return_value={}) as change:
                bridge.command(['text-color', 'next'])
            change.assert_called_once_with('text_color', expected)
        with self.assertRaises(ValueError):
            bridge.save_offline(dict(text_color='nonsense'))

    def test_font_steps_and_clamps(self):
        for current, word, expected in ((24, 'bigger', 28), (24, 'smaller', 20), (62, 'bigger', 64), (14, 'smaller', 12)):
            with patch.object(bridge, 'send', return_value=dict(settings=dict(font_size=current))), \
                 patch.object(bridge, 'change_setting', return_value={}) as change:
                bridge.command(['font', word])
            change.assert_called_once_with('font_size', expected)
        with patch.object(bridge, 'change_setting', return_value={}) as change:
            bridge.command(['font', '99'])
        change.assert_called_once_with('font_size', 64)
        for bad in ('huge', '-4', '1e3', ''):
            with self.assertRaises(ValueError):
                bridge.command(['font', bad] if bad else ['font'])

    def test_font_saved_without_running_controller(self):
        with patch.object(bridge, 'request', side_effect=FileNotFoundError):
            bridge.command(['font', 'bigger'])
        self.assertEqual(core.load_settings()['font_size'], core.DEFAULTS['font_size'] + 4)

    def test_follow_toggles_current_value(self):
        with patch.object(bridge, 'send', return_value=dict(settings=dict(auto_scroll=True))), \
             patch.object(bridge, 'change_setting', return_value={}) as change:
            bridge.command(['follow'])
        change.assert_called_once_with('auto_scroll', False)

    def test_refused_change_while_translating_is_an_error(self):
        import runtime_check   # a controller of the installed code
        with patch.object(bridge, 'request', return_value=dict(running=True, settings=dict(target='German'),
                                                              code=runtime_check.code_fingerprint())):
            result = bridge.command(['target', 'French'])
        self.assertIn('stop captions', result['error'])

    def test_rejects_unknown_actions_and_values(self):
        for argv in (['dance'], ['target', 'Klingon'], ['input', 'Line in'], ['follow', 'maybe'], ['stop', 'now']):
            with self.assertRaises(ValueError):
                bridge.command(argv)

    def test_settings_opens_popup_through_argv(self):
        with patch.object(bridge.subprocess, 'Popen') as popen:
            bridge.command(['settings'])
        self.assertEqual(popen.call_args.args[0], ['omarchy-shell', 'shell', 'toggle', 'ubruckhaus.video-trans', '{}'])

    def test_cli_exit_codes(self):
        with patch('builtins.print'):
            self.assertEqual(bridge.cli(['help']), 0)
            self.assertEqual(bridge.cli(['dance']), 2)
            with patch.object(bridge, 'send', return_value=dict(error='Video Trans: failed')):
                self.assertEqual(bridge.cli(['start']), 1)


if __name__ == '__main__':
    unittest.main()


class SocketOwnerTests(unittest.TestCase):
    def test_request_sends_nothing_to_another_accounts_socket(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'video-trans.sock')
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(path)
            server.listen(1)
            self.addCleanup(server.close)
            received = []

            def run():
                connection, _ = server.accept()
                with connection:
                    connection.settimeout(1)
                    try:
                        received.append(connection.recv(4096))
                    except OSError:
                        pass
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            with patch.object(bridge, 'socket_path', return_value=path), patch('core.peer_is_me', return_value=False):
                with self.assertRaises(PermissionError):
                    bridge.request(dict(action='configure', token='private-token'))
            thread.join(2)
            self.assertEqual(received, [b''])
