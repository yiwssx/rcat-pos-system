import {
  BadRequestException,
  ConflictException,
  NotFoundException,
} from "@nestjs/common";
import { digestOpaqueSecret } from "../../../../libs/server-auth/src";
import { ApiRequest, header } from "../auth/request-security";
import type { DatabaseAccess } from "../database/db-access";
import type { GuestRequestBudgetService } from "../ordering/guest-request-budget.service";
import { validatePaymentSlipPng } from "./payment-slip-png.core";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const TRACKING_BEARER = /^Bearer ([A-Za-z0-9_-]{43})$/;

export function paymentSlipSqlError(error: unknown): never {
  const code =
    error && typeof error === "object" && "code" in error
      ? (error as { code: unknown }).code
      : undefined;
  if (code === "42501" || code === "28000" || code === "22P02") {
    throw new NotFoundException("Payment evidence unavailable");
  }
  if (code === "P0009" || code === "23505") {
    throw new ConflictException("Payment evidence changed or was already used");
  }
  if (code === "22023" || code === "23514") {
    throw new BadRequestException("Invalid payment evidence");
  }
  throw error;
}

export async function submitGuestPaymentSlip(
  database: Pick<DatabaseAccess, "auth">,
  budget: Pick<GuestRequestBudgetService, "consume">,
  req: ApiRequest,
  orderId: string,
  raw: unknown,
): Promise<Record<string, unknown>> {
  // Nonpayment releases must not process image contents, even when a
  // caller presents a syntactically valid tracking token. The SQL release
  // check below remains authoritative and is repeated at mutation time.
  if (
    process.env["RCAT_POS_PAYMENT_QR_RELEASE_APPROVED"] !== "true" ||
    process.env["RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED"] !== "true"
  ) {
    throw new NotFoundException("Payment evidence unavailable");
  }
  if (!UUID.test(orderId)) {
    throw new NotFoundException("Payment evidence unavailable");
  }
  const token = TRACKING_BEARER.exec(header(req, "authorization") ?? "")?.[1];
  if (!token) throw new NotFoundException("Payment evidence unavailable");
  await budget.consume(req, "tracking", token);
  if (header(req, "content-type") !== "image/png") {
    throw new BadRequestException("Payment evidence must be a PNG image");
  }
  let evidence: ReturnType<typeof validatePaymentSlipPng>;
  try {
    evidence = validatePaymentSlipPng(raw);
  } catch {
    throw new BadRequestException("Invalid or oversized payment PNG");
  }
  try {
    const result = await database.auth((client) =>
      client.query<{ data: Record<string, unknown> }>(
        "SELECT rcat_private.guest_submit_payment_slip($1,$2,$3,$4,$5) AS data",
        [
          orderId,
          digestOpaqueSecret(token),
          evidence.png,
          evidence.sha256,
          process.env["RCAT_POS_PAYMENT_QR_RELEASE_APPROVED"] === "true" &&
            process.env["RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED"] === "true",
        ],
      ),
    );
    return result.rows[0]!.data;
  } catch (error) {
    paymentSlipSqlError(error);
  }
}
