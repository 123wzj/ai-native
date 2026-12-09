import json
import os
import signal
import subprocess
import sys
from base64 import b64decode
from binascii import Error as Base64Error
from pathlib import Path
from tempfile import TemporaryDirectory

from ai_native.runtime.creation import CreationPlan
from ai_native.runtime.package import PackageError


def run_browser(entry: bytes, inputs: list[dict], viewport: dict | None = None) -> list[str]:
    return verify(entry, inputs, viewport)['errors']


def verify_campaign(entry: bytes) -> dict:
    return verify(entry, [], campaign=True)


def verify_arcade(entry: bytes) -> dict:
    return verify(entry, [], arcade=True)


def verify_creation(entry: bytes, spec: CreationPlan) -> dict:
    assert spec.playtest is not None
    return verify(entry, [], scenario={'level_count': spec.level_count, 'test': spec.playtest.model_dump()})


def capture_cover(entry: bytes) -> bytes:
    result = verify(entry, [], {'width': 800, 'height': 450}, capture=True)
    if result['errors'] or not result.get('screenshot'):
        raise PackageError('无法截取游戏画面')
    try:
        return b64decode(result['screenshot'], validate=True)
    except Base64Error:
        raise PackageError('游戏截图响应无效') from None


def verify(
    entry: bytes, inputs: list[dict], viewport: dict | None = None, campaign: bool = False,
    scenario: dict | None = None, capture: bool = False, arcade: bool = False,
) -> dict:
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
            with subprocess.Popen(
                [sys.executable, '-m', 'ai_native.runtime.browser'],
                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding='utf-8', start_new_session=os.name != 'nt',
            ) as process:
                try:
                    output, _ = process.communicate(
                        json.dumps({'path': str(path), 'inputs': inputs, 'viewport': viewport,
                                    'campaign': campaign, 'scenario': scenario, 'capture': capture, 'arcade': arcade}),
                        timeout=40 if campaign or arcade or scenario is not None else 18,
                    )
                except subprocess.TimeoutExpired:
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)],
                                       capture_output=True, timeout=4, check=False)
                        if process.poll() is None:
                            process.kill()
                    else:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    raise
            if process.returncode != 0:
                return {'errors': ['浏览器验证器执行失败']}
            return json.loads(output)
        except subprocess.TimeoutExpired:
            return {'errors': ['游戏启动或操作超过验证时限']}
        except (OSError, ValueError, KeyError):
            return {'errors': ['浏览器验证器未能运行，请检查 Chromium 安装']}
