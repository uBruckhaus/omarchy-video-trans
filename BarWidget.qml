import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Theme
import qs.Ui as Ui
import "corners.js" as Corners

Ui.BarWidget {
  id: root
  moduleName: "ubruckhaus.video-trans"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight
  readonly property bool opened: panel.opened
  readonly property bool popoutSwitchClosing: panel.popoutSwitchClosing
  function open() { panel.open() }
  function close() { panel.close() }
  function closeForPopoutSwitch() { panel.closeForPopoutSwitch() }

  // Corners of the popup's cards and controls, and the F12 screenshot key (the popup's Panel
  // group). Both live in this widget's shell.json entry, the defaults as no key; the caption
  // settings stay in ~/.config/video-trans/settings.json.
  readonly property string cornersSetting: Corners.choice(String(root.setting("corners", "windows")))
  readonly property var corners: Corners.sizes(cornersSetting, Theme.Style.cornerRadius)
  readonly property bool screenshotKey: root.setting("screenshotKey", true) !== false
  function saveSetting(key, value, fallback) {
    if (!root.bar || !root.bar.shell || typeof root.bar.shell.updateEntryInline !== "function") return
    var next = Object.assign({}, root.settings || {})
    if (value === fallback) delete next[key]
    else next[key] = value
    root.bar.shell.updateEntryInline(root.moduleName, next)
  }
  function setCorners(code) { saveSetting("corners", Corners.choice(code), "windows") }
  function setScreenshotKey(on) { saveSetting("screenshotKey", on === true, true) }

  // Translating (or starting): the icon turns the theme's green.
  property bool running: false
  property string target: ""
  property color green: "#66c98b"
  function accept(state) {
    running = state.running === true || state.starting === true
    if (state.settings && state.settings.target) target = state.settings.target
  }
  Connections { target: panel; function onSessionStateChanged() { root.accept(panel.sessionState) } }

  // Ask the controller over its owner-only socket. Connect only when the socket exists:
  // no socket means Video Trans is not running, and failed connects would fill the shell log.
  // The socket's path comes from bridge.py (core.runtime_dir): a checked private folder of this
  // user, never shared /tmp. Asked once; retried by the timer below while it is unknown.
  property string socketPath: ""
  Process {
    id: socketPathProbe
    running: true
    command: ["bash", Qt.resolvedUrl("bridge.sh").toString().replace(/^file:\/\//, ""), "--socket-path"]
    stdout: StdioCollector {
      onStreamFinished: {
        var path = text.trim()
        if (path.charAt(0) === "/" && path.slice(-5) === ".sock" && path.indexOf("\n") < 0) root.socketPath = path
      }
    }
  }
  Socket {
    id: controller
    path: root.socketPath
    // "brief": only running/starting/target, a small fixed-shape reply (no model list or status text).
    function ask() { write('{"action":"brief","keep":true}\n'); flush() }
    onConnectionStateChanged: if (connected) ask()
    // The connection stays open while Video Trans runs; it only ends when the controller exits.
    // Quickshell sets connected back to false by itself; setting it here, inside the error
    // signal of a closed connection, makes quickshell 0.3.2 free the socket twice and crash.
    onError: root.running = false
    parser: SplitParser {
      onRead: function(line) {
        try { root.accept(JSON.parse(line)) } catch (e) {}
      }
    }
  }
  Process {
    id: probe
    command: ["test", "-S", controller.path]
    onExited: function(code) {
      if (code !== 0) root.running = false
      else if (!controller.connected) controller.connected = true
    }
  }
  Timer {
    interval: 2000; repeat: true; running: true; triggeredOnStart: true
    onTriggered: {
      if (!root.socketPath) { if (!socketPathProbe.running) socketPathProbe.running = true }
      else if (controller.connected) controller.ask()
      else if (!probe.running) probe.running = true
    }
  }
  // The tray icon Launch & Bind lists under "Running in the bar". One per session:
  // tray.py holds a lock, so instances on other monitors exit at once. Without a runtime
  // whose setup receipt matches the current lock (runtime_check.py) tray.sh exits without
  // running it; retry so the tray appears after setup.
  Process {
    id: tray
    command: ["bash", Qt.resolvedUrl("tray.sh").toString().replace(/^file:\/\//, "")]
    running: true
  }
  Timer { interval: 30000; repeat: true; running: true; onTriggered: if (!tray.running) tray.running = true }
  FileView {
    path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/omarchy/current/theme/colors.toml"
    watchChanges: true
    onFileChanged: reload()
    onLoaded: {
      var match = text().match(/^\s*green\s*=\s*"(#[0-9a-fA-F]{6})"/m)
      if (match) root.green = match[1]
    }
  }

  VideoTransPanel { id: panel; bar: root.bar; anchorItem: button; hostWidget: root }
  Ui.BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: ""
    active: root.running
    activeColor: root.green
    tooltipText: "Video Trans · " + (root.running ? "translating" + (root.target ? " → " + root.target : "") : "off") +
                 "\nClick: caption controls · Right-click: " + (root.running ? "stop" : "start") + " captions"
    onPressed: function(button) {
      if (button === Qt.RightButton) panel.request({action: root.running ? "stop" : "start"})
      else panel.toggle()
    }
  }
}
