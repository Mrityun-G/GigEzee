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

  test('the locations map tells OpenStreetMap which site is asking', async ({ page }) => {
    // Even under a Referrer-Policy that hides the site's address
    await page.addInitScript(() => document.addEventListener('DOMContentLoaded', () => {
      const policy = Object.assign(document.createElement('meta'), { name: 'referrer', content: 'same-origin' });
      document.head.append(policy);
    }));
    await page.route('https://*.tile.openstreetmap.org/**', (route) => route.abort());

    // OpenStreetMap answers "403 Access blocked" to tiles requested without it
    const tile = page.waitForRequest(/tile\.openstreetmap\.org/, { timeout: 30000 });
    await page.goto(`${OWNER_PORTAL}#/locations`);
    expect((await (await tile).allHeaders()).referer).toBe(OWNER_PORTAL);
  });

  test('the Super Admin sees what Google Cloud costs and the credit left', async ({ page }) => {
    const errors = watchErrors(page);
    await page.goto(OWNER_PORTAL);
    await page.getByRole('link', { name: 'Google Cloud Spending' }).click();
    await expect(page.getByText('Credit left')).toBeVisible();
    await expect(page.getByText('of ₹27,732', { exact: true })).toBeVisible();
    await expect(page.getByText('Cloud SQL')).toBeVisible();
    expect(errors).toEqual([]);
  });

  test('staff see who has no phone number and remind them', async ({ page }) => {
    const errors = watchErrors(page);
    await page.goto(`${OWNER_PORTAL}#/notifications`);
    await expect(page.getByText(/have no valid phone number/)).toBeVisible();
    await page.getByRole('button', { name: 'Ask them to add it' }).click();
    await expect(page.getByText(/^Asked \d+ people to add their phone number/)).toBeVisible();
    await expect(page.getByText('Please add your phone number').first()).toBeVisible();

    await page.getByRole('link', { name: 'See who' }).click();
    await expect(page.getByRole('checkbox', { name: 'No phone number' })).toBeChecked();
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

test.describe('Scenario I: staff add a partner and approve their documents', () => {
  test('the form adds the partner, and approving in the side panel updates the list behind it', async ({ page }) => {
    const errors = watchErrors(page);
    const stamp = Date.now();
    const name = `Nina Kumar ${stamp}`;
    const email = `nina.${stamp}@example.com`;
    const pdf = (file) => ({ name: file, mimeType: 'application/pdf', buffer: Buffer.from(`%PDF-1.4\n${'0'.repeat(200)}`) });

    await page.goto(`${OWNER_PORTAL}#/partners`);
    await page.getByRole('button', { name: 'Add partner' }).click();
    const form = page.getByRole('dialog', { name: 'Add a partner' });

    // Nothing filled in: the form says what's missing and sends nothing
    await form.getByRole('button', { name: 'Add partner' }).click();
    await expect(form.getByText("Enter the partner's full name.")).toBeVisible();

    await form.getByLabel('Full name').fill(name);
    await form.getByLabel('Mobile number').fill('98400 12345');
    await form.getByLabel('Email').fill(email);
    // A new partner has no approved police certificate
    await expect(form.getByRole('checkbox', { name: /Child Care/ })).toBeDisabled();
    await form.getByRole('checkbox', { name: /Plumbing/ }).check();
    await form.getByLabel(/: their price/).fill('450');
    await form.getByLabel('Aadhaar').setInputFiles(pdf('aadhaar.pdf'));
    await form.getByLabel('PAN card').setInputFiles(pdf('pan.pdf'));
    await form.getByLabel('Voter ID').setInputFiles(pdf('voter.pdf'));
    await form.getByRole('button', { name: 'Add partner' }).click();

    const done = page.getByRole('dialog', { name: 'Partner added' });
    await expect(done.getByText(`${name}'s partner account and login are made for ${email}.`)).toBeVisible();
    await expect(done.getByText('Offers: Plumbing & Repair.')).toBeVisible();
    await expect(done.getByText('Voter ID uploaded, waiting in Partner verification.')).toBeVisible();
    await done.getByRole('button', { name: 'Close' }).click();

    // Approving in the side panel changes the row behind it, with no reload
    const row = page.locator('tbody tr', { hasText: name });
    await expect(row.getByText('ID: Waiting for review')).toBeVisible();
    await row.click();
    await page.getByRole('button', { name: 'Approve ID' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Approve', exact: true }).click();
    await expect(row.getByText('Verified tick')).toBeVisible();

    expect(errors).toEqual([]);
  });
});

test.describe('A customer no partner nearby could take', () => {
  test('staff see the request, pick a partner farther away and link them', async ({ page }) => {
    const errors = watchErrors(page);

    await page.goto(OWNER_PORTAL);
    await expect(page.getByText('Mani Kumar needs a partner for')).toBeVisible();
    await expect(page.getByLabel('1 waiting')).toBeVisible();

    await page.getByRole('link', { name: /Partner Requests/ }).click();
    await page.getByRole('button', { name: 'Find a partner' }).click();

    const hari = page.getByRole('row', { name: /Hari Prasad/ });
    await expect(hari).toContainText('7 km');
    await hari.getByRole('button', { name: 'Link', exact: true }).click();
    await page.getByRole('button', { name: 'Link them' }).click();

    await expect(page.getByText('The booking is now in Bookings.')).toBeVisible();
    await expect(page.getByText('Nobody is waiting for a partner.')).toBeVisible();
    expect(errors).toEqual([]);
  });
});
