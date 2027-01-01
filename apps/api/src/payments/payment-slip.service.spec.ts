import { NotFoundException } from "@nestjs/common";
import { describe, expect, it, vi, afterEach } from "vitest";
import type { ApiRequest } from "../auth/request-security";
import type { DatabaseAccess } from "../database/db-access";
import type { GuestRequestBudgetService } from "../ordering/guest-request-budget.service";
import { submitGuestPaymentSlip } from "./payment-slip-submit.core";

const pngValidation = vi.hoisted(() => vi.fn());
vi.mock("./payment-slip-png.core", () => ({
  validatePaymentSlipPng: pngValidation,
}));

afterEach(() => {
  vi.unstubAllEnvs();
  pngValidation.mockClear();
});

describe("Nonpayment slip submission boundary", () => {
  it.each([
    ["false", "false"],
    ["true", "false"],
    ["false", "true"],
    ["", ""],
  ])(
    "refuses processing when either release flag is disabled",
    async (qrFlag, slipFlag) => {
      vi.stubEnv("RCAT_POS_PAYMENT_QR_RELEASE_APPROVED", qrFlag);
      vi.stubEnv("RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED", slipFlag);
      const database = { auth: vi.fn() };
      const budget = { consume: vi.fn() };
      const request = {
        headers: {
          authorization: `Bearer ${"A".repeat(43)}`,
          "content-type": "image/png",
        },
      } as ApiRequest;
      await expect(
        submitGuestPaymentSlip(
          database as unknown as DatabaseAccess,
          budget as unknown as GuestRequestBudgetService,
          request,
          "00000000-0000-4000-8000-000000000001",
          Buffer.alloc(80),
        ),
      ).rejects.toBeInstanceOf(NotFoundException);
      expect(pngValidation).not.toHaveBeenCalled();
      expect(budget.consume).not.toHaveBeenCalled();
      expect(database.auth).not.toHaveBeenCalled();
    },
  );
  it("retains the SQL release check if approval changes after initial admission", async () => {
    vi.stubEnv("RCAT_POS_PAYMENT_QR_RELEASE_APPROVED", "true");
    vi.stubEnv("RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED", "true");
    const png = Buffer.alloc(80);
    const sha256 = Buffer.alloc(32);
    pngValidation.mockReturnValue({ png, sha256 });
    const query = vi.fn(async () => ({
      rows: [{ data: { accepted: false } }],
    }));
    const database = {
      auth: vi.fn(async (fn: (client: { query: typeof query }) => unknown) =>
        fn({ query }),
      ),
    };
    const budget = {
      consume: vi.fn(async () => {
        vi.stubEnv("RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED", "false");
      }),
    };
    const request = {
      headers: {
        authorization: `Bearer ${Buffer.alloc(32, 7).toString("base64url")}`,
        "content-type": "image/png",
      },
    } as ApiRequest;
    const order = "00000000-0000-4000-8000-000000000001";
    await expect(
      submitGuestPaymentSlip(
        database as unknown as DatabaseAccess,
        budget as unknown as GuestRequestBudgetService,
        request,
        order,
        png,
      ),
    ).resolves.toEqual({ accepted: false });
    expect(query).toHaveBeenCalledOnce();
    expect(query).toHaveBeenCalledWith(
      expect.stringContaining("guest_submit_payment_slip"),
      [order, expect.any(Buffer), png, sha256, false],
    );
  });
});
