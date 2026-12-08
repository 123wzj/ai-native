import json
import os
import sys
from pathlib import Path

from playwright.sync_api import Error, sync_playwright

from ai_native.runtime.package import CSP

RUNTIME_URL = 'http://runtime.invalid/game'
KEYS = {'Space', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'KeyW', 'KeyA', 'KeyS', 'KeyD', 'Enter'}


def run(entry: bytes, inputs: list[dict], viewport: dict | None = None) -> list[str]:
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
        browser.close()
    return errors


def main() -> None:
    payload = json.loads(sys.stdin.read())
    try:
        errors = run(Path(payload['path']).read_bytes(), payload['inputs'], payload.get('viewport'))
        print(json.dumps({'errors': errors}))
    except Error:
        print(json.dumps({'errors': ['浏览器未在时限内启动游戏或完成验证']}))


if __name__ == '__main__':
    main()
