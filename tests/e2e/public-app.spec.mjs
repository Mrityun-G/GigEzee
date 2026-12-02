// The customer app's public screens in a real browser: landing, the way
// in to log in, form checks, and layouts at phone, tablet and desktop
// sizes. Nothing here signs in (that would need the live Firebase
// project); see reports/END_TO_END_TEST_REPORT.md.
import { expect, test } from '@playwright/test';

const APP = 'http://localhost:5173/';

const SIZES = [
  { name: 'small phone', width: 320, height: 640 },
  { name: 'Android phone', width: 412, height: 915 },
  { name: 'iPhone', width: 390, height: 844 },
  { name: 'tablet', width: 820, height: 1180 },
  { name: 'desktop', width: 1366, height: 900 }
];

for (const size of SIZES) {
  test(`landing page at ${size.name} (${size.width}px): loads, no errors, nothing spills sideways`, async ({ page }) => {
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.setViewportSize({ width: size.width, height: size.height });
    await page.goto(APP);

    const start = page.getByRole('button', { name: /Get Started/i });
    await expect(start).toBeVisible();

    // Thumb-sized: at least 44px tall
    const box = await start.boundingBox();
    expect(box.height).toBeGreaterThanOrEqual(44);

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);

    // Every image on the page loaded
    const broken = await page.evaluate(() =>
      [...document.images].filter((img) => img.complete && img.naturalWidth === 0).map((img) => img.src)
    );
    expect(broken).toEqual([]);
    expect(errors).toEqual([]);
  });
}

test('the way to the customer login, and its form checks', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(APP);
  await page.getByRole('button', { name: /Get Started/i }).click();

  // Welcome: the member card's log in button
  const login = page.getByRole('button', { name: /log ?in/i }).first();
  await expect(login).toBeVisible();
  await login.click();

  await expect(page.getByText(/Log In/).first()).toBeVisible();
  const email = page.getByPlaceholder('you@example.com');
  const submit = page.getByRole('button', { name: /^Log In$/ });

  // Empty form: the button stays off
  await expect(submit).toBeDisabled();

  // Google sign-in is offered on the log in screen
  await expect(page.getByRole('button', { name: /Continue with Google/i })).toBeVisible();

  // A badly typed email can't be sent. Log in just keeps the button off;
  // the sign-up form also says why.
  await email.fill('not-an-email');
  await expect(submit).toBeDisabled();
  await page.getByRole('button', { name: /^Sign Up$/ }).click();
  await page.getByPlaceholder('you@example.com').fill('not-an-email');
  await expect(page.getByText('Enter a valid email address.').first()).toBeVisible();
  await expect(page.getByRole('button', { name: /^Create Account$/ })).toBeDisabled();
  expect(errors).toEqual([]);
});

test('the book-by-phone screen opens from the landing page', async ({ page }) => {
  await page.goto(APP);
  await page.getByRole('button', { name: /No smartphone/i }).click();
  await expect(page.locator('main')).toBeVisible();
  await expect(page.getByRole('button', { name: /Get Started/i })).toHaveCount(0);
});
