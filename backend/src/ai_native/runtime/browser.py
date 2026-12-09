import json
import os
import sys
from base64 import b64encode
from pathlib import Path

from playwright.sync_api import Error, Page, sync_playwright

from ai_native.runtime.creation import PlayClick, PlayKey, Playtest, PlayWait
from ai_native.runtime.package import CSP

RUNTIME_URL = 'http://runtime.invalid/game'
KEYS = {'Space', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'KeyW', 'KeyA', 'KeyS', 'KeyD', 'Enter'}


def playtest(page: Page, count: int, tests: Playtest) -> dict:
    root = page.locator('[data-game-root]')

    def observe() -> dict:
        reported = root.evaluate('root => [root.dataset.gamePhase, root.dataset.gameLevelCount, '
                                 'root.dataset.gameLevel, root.dataset.gameProgress]')
        phase, total, level, progress = reported
        if phase not in {'ready', 'playing', 'won', 'lost'} or any(
            not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 9
            for value in (total, level, progress)
        ):
            raise ValueError('游戏根节点未报告有效的玩法状态')
        if int(total) != count:
            raise ValueError(f'策划要求 {count} 关，游戏报告 {int(total)} 关')
        if not (1 <= int(level) <= count if count else int(level) == 0):
            raise ValueError('当前关卡超出策划范围')
        return {'phase': phase, 'level': int(level), 'progress': int(progress)}

    def initial() -> dict:
        state = observe()
        if state['phase'] not in {'ready', 'playing'} or state['level'] != int(count > 0) or state['progress']:
            raise ValueError('游戏未从规定的初始关卡和进度启动')
        return state

    states = []
    try:
        states.append(initial())
        for action in tests.actions:
            if isinstance(action, PlayWait):
                page.wait_for_timeout(action.ms)
                states.append(observe())
                continue
            for _ in range(action.repeat):
                if isinstance(action, PlayKey):
                    page.keyboard.press(action.key, delay=action.hold_ms)
                elif isinstance(action, PlayClick):
                    page.locator(f'[data-game-action="{action.target}"]').click(timeout=1200)
                page.wait_for_timeout(50)
                states.append(observe())
        levels = list(dict.fromkeys(state['level'] for state in states))
        if count and levels != list(range(1, count + 1)):
            raise ValueError(f'试玩观察到关卡 {levels}，应依次进入全部 {count} 关')
        if tests.expected == 'progress':
            if not any(state['progress'] > states[0]['progress'] for state in states):
                raise ValueError('试玩输入没有推动玩法进度')
        elif states[-1]['phase'] != tests.expected:
            raise ValueError(f'试玩预期结果为 {tests.expected}，实际为 {states[-1]["phase"]}')
        page.reload(wait_until='domcontentloaded', timeout=4000)
        page.locator('[data-game-root]').wait_for(state='visible', timeout=2000)
        initial()
        return {'passed': True, 'states': states, 'visited_levels': levels if count else [], 'restarted': True}
    except ValueError as exc:
        return {'passed': False, 'states': states, 'error': str(exc)}
    except Error:
        return {'passed': False, 'states': states, 'error': '验收输入无法操作游戏或读取状态'}

def run(
    entry: bytes, inputs: list[dict], viewport: dict | None = None, campaign: bool = False,
    scenario: dict | None = None, capture: bool = False, arcade: bool = False,
) -> dict:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, executable_path=os.getenv('ARCADE_BROWSER_EXECUTABLE')
        )
        context = browser.new_context(
            service_workers='block', viewport=viewport or {'width': 720, 'height': 480}
        )
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(error.message[:180]))

        def serve(route):
            if route.request.url == RUNTIME_URL and route.request.is_navigation_request():
                route.fulfill(
                    status=200,
                    body=entry,
                    headers={
                        'Content-Type': 'text/html; charset=utf-8',
                        'Content-Security-Policy': CSP,
                    },
                )
            else:
                route.abort()

        context.route('**/*', serve)
        page.goto(RUNTIME_URL, wait_until='domcontentloaded', timeout=4000)
        page.locator('[data-game-root]').wait_for(state='visible', timeout=2000)
        for event in inputs[:120]:
            if event['code'] in KEYS:
                page.keyboard.press(event['code'])
        page.wait_for_timeout(100)
        report = page.evaluate('() => window.verifyCampaign()') if campaign and not errors else None
        if arcade and not errors:
            report = page.evaluate('() => window.verifyArcade()')
        if scenario is not None and not errors:
            report = playtest(page, scenario['level_count'], Playtest.model_validate(scenario['test']))
        screenshot = page.screenshot(timeout=4000, animations='disabled') if capture and not errors else None
        browser.close()
    return {'errors': errors, 'report': report, 'screenshot': b64encode(screenshot).decode() if screenshot else None}


def main() -> None:
    payload = json.loads(sys.stdin.read())
    try:
        result = run(
            Path(payload['path']).read_bytes(), payload['inputs'], payload.get('viewport'),
            payload.get('campaign', False), payload.get('scenario'), payload.get('capture', False), payload.get('arcade', False),
        )
        print(json.dumps(result))
    except Error:
        print(json.dumps({'errors': ['浏览器未在时限内启动游戏或完成验证']}))


if __name__ == '__main__':
    main()
