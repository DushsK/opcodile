import { draft, expect, open, test } from './test';

const DRAW = `main:   li   $v0, 41
        syscall
        li   $v0, 1
        syscall
        li   $v0, 10
        syscall
`;

test('a run without a seed can be repeated with the same random numbers', async ({ page }) => {
  await draft(page, DRAW);
  await open(page, '/');
  const log = page.getByRole('log', { name: 'Program output' }), keep = page.getByRole('checkbox', { name: /^Same random numbers in every run \(seed \d+\)$/ });
  const run = async () => {
    await page.keyboard.press('F5');
    await expect(page.locator('header [role=status]')).toHaveText(/^Finished/);
    return (await log.textContent())!.match(/^-?\d+/)![0];
  };
  await page.getByRole('tab', { name: 'Console' }).click();
  await expect(keep).toHaveCount(0);
  const first = await run();
  await expect(keep).not.toBeChecked();
  await keep.check();
  await page.getByRole('button', { name: /^Reset/ }).click();
  await expect(page.locator('header [role=status]')).toHaveText(/^Loaded/);
  await expect(keep).toBeChecked();
  expect(await run()).toBe(first);
  await page.getByRole('button', { name: /^Reset/ }).click();
  await expect(page.locator('header [role=status]')).toHaveText(/^Loaded/);
  await keep.click(); // it goes away with its tick, as this run has drawn nothing yet
  await expect(keep).toHaveCount(0);
  expect(await run()).not.toBe(first); // one time in a million it is
});
