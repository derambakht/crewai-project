import { resolveEnv } from "../util/common.js";
/**
 * Turns an auth config into headers / query parameters for upstream requests.
 * Secrets are resolved from the environment on every call, and OAuth2
 * client-credentials tokens are cached until shortly before they expire.
 */
export class AuthHandler {
    auth;
    cachedToken;
    constructor(auth) {
        this.auth = auth;
    }
    async material() {
        const a = resolveEnv(this.auth);
        switch (a.type) {
            case "none":
                return { headers: {}, query: {} };
            case "bearer":
                return { headers: { Authorization: `Bearer ${a.token}` }, query: {} };
            case "basic":
                return {
                    headers: {
                        Authorization: `Basic ${Buffer.from(`${a.username}:${a.password}`).toString("base64")}`,
                    },
                    query: {},
                };
            case "apiKey":
                return a.in === "query"
                    ? { headers: {}, query: { [a.name]: a.value } }
                    : { headers: { [a.name]: a.value }, query: {} };
            case "oauth2_client_credentials": {
                const token = await this.clientCredentialsToken(a);
                return { headers: { Authorization: `Bearer ${token}` }, query: {} };
            }
        }
    }
    /** Forget a cached token (e.g. after a 401 from upstream). */
    invalidate() {
        this.cachedToken = undefined;
    }
    async clientCredentialsToken(a) {
        if (this.cachedToken && this.cachedToken.expiresAt > Date.now() + 30_000) {
            return this.cachedToken.token;
        }
        const body = new URLSearchParams({ grant_type: "client_credentials" });
        if (a.scope)
            body.set("scope", a.scope);
        if (a.audience)
            body.set("audience", a.audience);
        const res = await fetch(a.tokenUrl, {
            method: "POST",
            headers: {
                "Content-Type": "application/x-www-form-urlencoded",
                Authorization: `Basic ${Buffer.from(`${encodeURIComponent(a.clientId)}:${encodeURIComponent(a.clientSecret)}`).toString("base64")}`,
            },
            body,
            signal: AbortSignal.timeout(15_000),
        });
        if (!res.ok) {
            throw new Error(`OAuth2 token request failed: HTTP ${res.status} ${await res.text()}`);
        }
        const json = (await res.json());
        if (!json.access_token)
            throw new Error("OAuth2 token response has no access_token");
        this.cachedToken = {
            token: json.access_token,
            expiresAt: Date.now() + (json.expires_in ?? 300) * 1000,
        };
        return json.access_token;
    }
}
//# sourceMappingURL=auth.js.map