import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def run_browser(entry: bytes, inputs: list[dict], viewport: dict | None = None) -> list[str]:
    # Keep service credentials out of the browser subprocess environment.
    names = {
        'SYSTEMROOT',
        'WINDIR',
        'PATH',
        'TMP',
        'TEMP',
        'TMPDIR',
        'HOME',
        'USERPROFILE',
        'LOCALAPPDATA',
        'APPDATA',
        'PLAYWRIGHT_BROWSERS_PATH',
        'LD_LIBRARY_PATH',
        'ARCADE_BROWSER_EXECUTABLE',
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in names}
    with TemporaryDirectory(prefix='arcade-runtime-') as directory:
        path = Path(directory) / 'index.html'
        path.write_bytes(entry)
        try:
            result = subprocess.run(
                [sys.executable, '-m', 'ai_native.runtime.browser'],
                input=json.dumps({'path': str(path), 'inputs': inputs, 'viewport': viewport}),
                env=env,
                capture_output=True,
                text=True,
                encoding='utf-8',
                check=True,
                timeout=18,
            )
            return json.loads(result.stdout)['errors']
        except subprocess.TimeoutExpired:
            return ['游戏启动或操作超过验证时限']
        except (subprocess.CalledProcessError, ValueError, KeyError):
            return ['浏览器验证器未能运行，请检查 Chromium 安装']
