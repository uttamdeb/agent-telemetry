'use strict';

// Deliberately list every distributable file. Never copy a checkout directory:
// it may contain a user's sole remaining ledger or private device metadata.
module.exports = Object.freeze([
  'dashboard.py', 'editor_snapshot.py', 'parser.py', 'antigravity.py', 'cursor_data.py', 'native.py',
  'session_names.py', 'accounts.py', 'release_notes.py', 'app_update.py', 'replay.py', 'local_servers.py',
  'local_servers_windows.py', 'ledger_backups.py', 'session_timeline.py', 'native_activity.py',
  'diagnostics.py',
  'index.html', 'chart.umd.min.js', 'manifest.json', 'sw.js',
  'LICENSE',
  'static/app.css', 'static/charts.js', 'static/core.js', 'static/views.js',
  'static/maintenance.js', 'static/release-notes.js', 'static/timeline.js',
  'static/replay.css', 'static/replay.js', 'static/replay-media.js', 'static/replay-scenes.js',
  'static/apple-touch-icon.png', 'static/icon-192.png', 'static/icon-512.png',
  'static/tool-icons/claude.svg', 'static/tool-icons/antigravity.svg', 'static/tool-icons/copilot.svg',
  'static/tool-icons/cursor.svg', 'static/tool-icons/hermes.svg',
  'static/tool-icons/openai.svg', 'static/tool-icons/openclaw.svg',
  'static/tool-icons/opencode.svg', 'static/tool-icons/README.md',
  'static/tool-icons/anthropic.svg', 'static/tool-icons/google.svg', 'static/tool-icons/meta.svg', 'static/tool-icons/microsoft.svg',
  'static/tool-icons/zai.svg', 'static/tool-icons/xai.svg', 'static/tool-icons/deepseek.svg', 'static/tool-icons/mistral.svg',
  'static/tool-icons/qwen.svg', 'static/tool-icons/moonshot.svg', 'static/tool-icons/minimax.svg',
  'static/tool-icons/LICENSE.lobe-icons.txt',
  'static/tool-icons/LICENSE.hermes.txt',
  'static/tool-icons/LICENSE.antigravity.txt',
  'static/tool-icons/LICENSE.openclaw.txt',
  'static/tool-icons/LICENSE.simple-icons.txt'
]);
