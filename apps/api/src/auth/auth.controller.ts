import {
  Body,
  Controller,
  Get,
  HttpCode,
  Param,
  Post,
  Req,
  Res,
  NotFoundException,
  Header,
} from "@nestjs/common";
import {
  encodeHostCookies,
  hasMerchantPermission,
  digestOpaqueSecret,
} from "../../../../libs/server-auth/src";
import { AuthService } from "./auth.service";
import { ApiRequest, requireAllowedOrigin } from "./request-security";
import { DatabaseAccess } from "../database/db-access";

interface CookieResponse {
  setHeader(name: string, value: string | string[]): void;
}
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

@Controller("auth")
export class AuthController {
  constructor(
    private readonly auth: AuthService,
    private readonly database: DatabaseAccess,
  ) {}

  @Post("login")
  @HttpCode(200)
  async login(
    @Req() req: ApiRequest,
    @Body() body: unknown,
    @Res({ passthrough: true }) res: CookieResponse,
  ) {
    requireAllowedOrigin(req);
    const result = await this.auth.login(req, body);
    res.setHeader("Cache-Control", "no-store");
    res.setHeader(
      "Set-Cookie",
      encodeHostCookies([
        { name: "__Host-rcat_session", value: result.token },
        { name: "__Host-rcat_csrf", value: result.csrf },
      ]),
    );
    return { userId: result.userId, authenticated: true };
  }

  @Get("me")
  async me(
    @Req() req: ApiRequest,
    @Res({ passthrough: true }) res: CookieResponse,
  ) {
    const session = await this.auth.session(req);
    res.setHeader("Cache-Control", "no-store");
    return {
      authenticated: true,
      userId: session.userId,
      platformRole: session.platformRole,
    };
  }

  @Get("merchant-stores")
  @Header("Cache-Control", "no-store")
  async merchantStores(@Req() req: ApiRequest) {
    const session = await this.auth.session(req);
    const result = await this.database.auth((client) =>
      client.query<{ data: { stores: unknown[] } }>(
        "SELECT rcat_private.merchant_store_scopes($1) AS data",
        [digestOpaqueSecret(session.token)],
      ),
    );
    return result.rows[0]?.data ?? { stores: [] };
  }

  @Post("logout")
  @HttpCode(204)
  async logout(
    @Req() req: ApiRequest,
    @Res({ passthrough: true }) res: CookieResponse,
  ): Promise<void> {
    requireAllowedOrigin(req);
    const session = await this.auth.session(req);
    this.auth.requireCsrf(req, session);
    await this.auth.logout(session.token);
    res.setHeader("Cache-Control", "no-store");
    res.setHeader(
      "Set-Cookie",
      encodeHostCookies([
        { name: "__Host-rcat_session", clear: true },
        { name: "__Host-rcat_csrf", clear: true },
      ]),
    );
  }
}

@Controller("tenants")
export class TenantStoreController {
  constructor(
    private readonly auth: AuthService,
    private readonly database: DatabaseAccess,
  ) {}

  @Get(":tenantId/stores")
  @Header("Cache-Control", "no-store")
  async stores(@Req() req: ApiRequest, @Param("tenantId") tenantId: string) {
    if (!UUID.test(tenantId)) {
      throw new NotFoundException();
    }
    const session = await this.auth.session(req);
    const role = await this.auth.membership(session.userId, tenantId);
    if (!role || !hasMerchantPermission(role, "store.read")) {
      throw new NotFoundException();
    }
    const result = await this.database.tenant(tenantId, (client) =>
      client.query<{ id: string; slug: string; display_name: string }>(
        "SELECT id,slug,display_name FROM rcat.stores ORDER BY slug",
      ),
    );
    return { tenantId, role, stores: result.rows };
  }
}
