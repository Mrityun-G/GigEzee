// Scenario E (admin investigates a booking) and Scenario H (a customer is
// refused) in a real browser, against the seeded demo API. See
// playwright.config.mjs for the servers.
import { expect, test } from '@playwright/test';

const OWNER_PORTAL = 'http://localhost:5174/';
const CUSTOMER_PORTAL = 'http://localhost:5175/';
const OWNER_API = 'http://127.0.0.1:8011';
const CUSTOMER_API = 'http://127.0.0.1:8012';

// Errors the page itself throws (not network refusals, which some tests expect)
const watchErrors = (page) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  return errors;
};

// A portal session for direct API checks, the way the portal opens one
const session = async (request, api) => {
  const response = await request.post(`${api}/admin/session`);
  return { response, token: response.ok() ? (await response.json()).session_token : null };
};

test.describe('Scenario E: staff investigate a booking', () => {
  test('the dashboard shows figures from the database', async ({ page, request }) => {
    const errors = watchErrors(page);
    const { token } = await session(request, OWNER_API);
    const bookings = await (await request.get(`${OWNER_API}/admin/bookings?page_size=1`, {
      headers: { 'X-Admin-Session': token }
    })).json();

    await page.goto(OWNER_PORTAL);
    await expect(page.getByRole('heading', { name: 'Dashboard' }).first()).toBeVisible();
    // Sidebar groups every section the Super Admin may open
    for (const title of ['Bookings', 'Payments', 'Service Evidence', 'Complaints & Disputes', 'Audit Logs']) {
      await expect(page.getByRole('link', { name: new RegExp(title) }).first()).toBeVisible();
    }
    expect(bookings.total).toBeGreaterThan(0);
    expect(errors).toEqual([]);
  });

  test('find a booking by its order id and open customer, partner, bill and history', async ({ page, request }) => {
    const errors = watchErrors(page);
    const { token } = await session(request, OWNER_API);
    const list = await (await request.get(`${OWNER_API}/admin/bookings?page_size=50`, {
      headers: { 'X-Admin-Session': token }
    })).json();
    const target = list.items.find((row) => row.firebase_order_id && row.payment_status === 'PAID') || list.items[0];

    await page.goto(`${OWNER_PORTAL}#/bookings`);
    const search = page.getByPlaceholder('Customer, partner, address, order or payment ID');
    await expect(search).toBeVisible();
    await search.fill(target.firebase_order_id);
    await expect(page.getByText(target.customer.name).first()).toBeVisible();

    await page.getByText(target.customer.name).first().click();
    // The booking inspector: both people, the bill, and its history
    await expect(page.getByText('Customer', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('Partner', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('The bill and who gets what')).toBeVisible();
    await expect(page.getByText(target.customer.name).first()).toBeVisible();
    expect(errors).toEqual([]);
  });

  test('payments, evidence, complaints and audit pages load with data or an empty state', async ({ page }) => {
    const errors = watchErrors(page);

    for (const section of ['payments', 'evidence', 'disputes', 'refunds', 'ledger', 'otp', 'audit', 'integrity']) {
      await page.goto(`${OWNER_PORTAL}#/${section}`);
      await expect(page.locator('main')).toBeVisible();
      await expect(page.getByText(/Something went wrong|Couldn't load/i)).toHaveCount(0);
    }

    expect(errors).toEqual([]);
  });
});

test.describe('Scenario H: a customer cannot use the admin portal', () => {
  test('the portal turns a signed-in customer away', async ({ page }) => {
    await page.goto(CUSTOMER_PORTAL);
    await expect(page.getByText(/staff/i).first()).toBeVisible();
    await expect(page.getByRole('link', { name: /Bookings/ })).toHaveCount(0);
    await expect(page.getByPlaceholder('Customer, partner, address, order or payment ID')).toHaveCount(0);
  });

  test('the admin API refuses the customer, with or without a session header', async ({ request }) => {
    const { response } = await session(request, CUSTOMER_API);
    expect(response.status()).toBe(403);

    for (const path of ['/admin/bookings', '/admin/users', '/admin/payments', '/admin/evidence/bookings', '/admin/audit']) {
      const reply = await request.get(`${CUSTOMER_API}${path}`, { headers: { 'X-Admin-Session': 'made-up' } });
      expect(reply.status(), path).toBe(403);
    }
  });
});
