import { test, expect, type Route } from '@playwright/test';

const ANSWER = '依勞動基準法第16條…';
const CITATIONS = ['勞動基準法-第16條.txt', '勞動基準法施行細則-第7條.txt'];

/** Fulfill a successful /api/ask response with the canned answer + citations. */
function mockAskSuccess(route: Route) {
  return route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ answer: ANSWER, citations: CITATIONS, id: 42 }),
  });
}

test('ask shows answer and sources', async ({ page }) => {
  await page.route('**/api/ask', mockAskSuccess);

  await page.goto('/');

  await page.locator('#question').fill('勞動契約終止的預告期間？');
  await page.getByRole('button', { name: /送出/ }).click();

  // Web-first assertions auto-wait for the answer to render.
  const answer = page.locator('[data-testid="answer"]');
  await expect(answer).toBeVisible();
  await expect(answer).toContainText(ANSWER);

  const sources = page.locator('[data-testid="source"]');
  await expect(sources).toHaveCount(2);
  await expect(sources.nth(0)).toContainText(CITATIONS[0]);
  await expect(sources.nth(1)).toContainText(CITATIONS[1]);
});

test('feedback submits', async ({ page }) => {
  await page.route('**/api/ask', mockAskSuccess);

  let feedbackBody: any = null;
  await page.route('**/api/feedback', (route) => {
    feedbackBody = route.request().postDataJSON();
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ status: 'ok' }),
    });
  });

  await page.goto('/');

  await page.locator('#question').fill('公司負責人的法定責任？');
  await page.getByRole('button', { name: /送出/ }).click();

  await expect(page.locator('[data-testid="answer"]')).toBeVisible();

  const thumbUp = page.locator('[data-testid="thumb-up"]');
  await thumbUp.click();

  // Confirmation text appears, button gets selected + disabled.
  await expect(page.getByText('已送出回饋')).toBeVisible();
  await expect(thumbUp).toHaveClass(/is-selected/);
  await expect(thumbUp).toBeDisabled();

  // Verify the posted body matched the contract.
  expect(feedbackBody).toMatchObject({ qa_id: 42, rating: 'up' });
});

test('error path shows friendly message', async ({ page }) => {
  await page.route('**/api/ask', (route) =>
    route.fulfill({
      status: 500,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'boom' }),
    })
  );

  await page.goto('/');

  await page.locator('#question').fill('這會失敗的問題');
  await page.getByRole('button', { name: /送出/ }).click();

  // Friendly inline error is shown.
  await expect(page.locator('[data-testid="error"]')).toBeVisible();

  // The page did not crash: the composer input is still present.
  await expect(page.locator('#question')).toBeVisible();
});
