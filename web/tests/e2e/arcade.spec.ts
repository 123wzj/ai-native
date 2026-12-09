import { expect, test } from '@playwright/test';
import { randomUUID } from 'node:crypto';

const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aFA0AAAAASUVORK5CYII=', 'base64');

test('register, upload, generate, preview, publish and play a remote artifact', async ({ page }) => {
  const game = `极光旅程 ${randomUUID().slice(0, 8)}`;
  await page.goto('/');
  await expect.poll(() => page.locator('.game-card').count()).toBeGreaterThanOrEqual(3);
  await page.getByRole('link', { name: '开始创作' }).click();
  await page.getByRole('link', { name: '登录或注册' }).click();
  await page.getByRole('button', { name: '注册邮箱账号' }).click();
  await page.getByLabel('邮箱').fill(`test-${randomUUID()}@example.com`);
  await page.getByLabel('密码').fill('end-to-end-passphrase');
  await page.getByRole('button', { name: '注册并登录' }).click();
  await expect(page).toHaveURL(/\/create$/);
  await page.reload();
  await page.getByLabel('游戏创意').fill(game);
  await page.getByLabel('素材图片').setInputFiles({ name: 'sprite.png', mimeType: 'image/png', buffer: image });
  await page.getByRole('button', { name: '生成游戏' }).click();
  await expect(page.getByText('生成完成', { exact: true })).toBeVisible({ timeout: 35000 });
  await expect(page.getByText('版本保存', { exact: true })).toBeVisible();
  await expect(page.getByText('生成封面', { exact: true })).toBeVisible();
  const cover = page.getByRole('img', { name: '生成的游戏封面' });
  await expect(cover).toBeVisible();
  await expect.poll(() => cover.evaluate(img => (img as HTMLImageElement).naturalWidth)).toBe(800);
  await page.getByRole('button', { name: '预览游戏' }).click();
  const frame = page.frameLocator('iframe[title="游戏运行区"]');
  await expect(frame.locator('[data-game-root]')).toBeVisible();
  await frame.getByRole('button', { name: '收集' }).click();
  await expect(frame.locator('output')).toHaveText('1');
  await expect(page.locator('iframe')).toHaveAttribute('sandbox', 'allow-scripts');
  const canReadHost = await frame.locator('canvas').evaluate(() => {
    try { return Boolean(window.parent.document.body); } catch { return false; }
  });
  expect(canReadHost).toBe(false);
  await page.getByRole('button', { name: '发布游戏' }).click();
  await expect(page.getByRole('link', { name: '游玩已发布版本' })).toBeVisible();
  await page.getByRole('link', { name: '发现' }).click();
  await expect(page.getByRole('heading', { name: game })).toBeVisible();
  await page.getByRole('link', { name: `游玩 ${game}`, exact: true }).click();
  await expect(frame.locator('canvas')).toBeVisible();
  const [logoutResponse] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === '/api/auth/logout'),
    page.getByRole('button', { name: '退出' }).click(),
  ]);
  expect(logoutResponse.status()).toBe(204);
  await expect(page.getByRole('link', { name: '登录', exact: true })).toBeVisible();
  await page.goto('/create');
  await expect(page.getByRole('link', { name: '登录或注册' })).toBeVisible();
});
