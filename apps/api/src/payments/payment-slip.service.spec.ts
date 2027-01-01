import { NotFoundException } from "@nestjs/common";
import { describe, expect, it, vi, afterEach } from "vitest";
import type { AuthService } from "../auth/auth.service";
import type { ApiRequest } from "../auth/request-security";
import type { DatabaseAccess } from "../database/db-access";
import type { GuestRequestBudgetService } from "../ordering/guest-request-budget.service";
import { PaymentSlipService } from "./payment-slip.service";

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
  ])(
    "refuses processing when either release flag is disabled",
    async (qrFlag, slipFlag) => {
      vi.stubEnv("RCAT_POS_PAYMENT_QR_RELEASE_APPROVED", qrFlag);
      vi.stubEnv("RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED", slipFlag);
      const database = { auth: vi.fn() };
      const budget = { consume: vi.fn() };
      const service = new PaymentSlipService(
        database as unknown as DatabaseAccess,
        {} as AuthService,
        budget as unknown as GuestRequestBudgetService,
      );
      const request = {
        headers: {
          authorization: `Bearer ${"A".repeat(43)}`,
          "content-type": "image/png",
        },
      } as ApiRequest;
      await expect(
        service.submitGuest(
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
});
