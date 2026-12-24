/**
 * The ID token that Cloud Run asks of every caller. Google issues it for an hour in exchange for an assertion signed with the key
 * of the service account that may call the API and nothing else. Neither the key nor a token is logged.
 */
import { Kept, type Answer, type Context } from "./kept";

const TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token";
/** A token is used until this long before it ends. */
const MARGIN_MS = 5 * 60_000;

/** The parts of the account's JSON key that are used here. */
export interface ServiceAccount { client_email: string; private_key: string; private_key_id: string }

/** Reads GOOGLE_SERVICE_ACCOUNT_KEY; null when it is empty, `{}` or anything else but such a key. */
export function serviceAccount(secret: string | undefined): ServiceAccount | null {
  try {
    const { client_email, private_key, private_key_id } = JSON.parse(secret ?? "") as Record<string, unknown>;
    if (typeof client_email !== "string" || typeof private_key !== "string" || typeof private_key_id !== "string") return null;
    return { client_email, private_key, private_key_id };
  } catch {
    // The parser's message quotes the text it failed on, here the key: it goes no further.
    return null;
  }
}

const base64url = (bytes: Uint8Array) =>
  btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
const utf8 = (text: string) => new TextEncoder().encode(text);
const segment = (value: unknown) => base64url(utf8(JSON.stringify(value)));

async function assertion(account: ServiceAccount, audience: string): Promise<string> {
  const der = Uint8Array.from(atob(account.private_key.replace(/-----[^-]+-----|\s/g, "")), (char) => char.charCodeAt(0));
  const algorithm = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
  const key = await crypto.subtle.importKey("pkcs8", der, algorithm, false, ["sign"]);
  const iat = Math.floor(Date.now() / 1000);
  const signed = `${segment({ alg: "RS256", typ: "JWT", kid: account.private_key_id })}.${segment({
    iss: account.client_email, aud: TOKEN_ENDPOINT, target_audience: audience, iat, exp: iat + 3600,
  })}`;
  return `${signed}.${base64url(new Uint8Array(await crypto.subtle.sign(algorithm.name, key, utf8(signed))))}`;
}

async function exchange(account: ServiceAccount, audience: string): Promise<Answer<string>> {
  const response = await fetch(TOKEN_ENDPOINT, {
    method: "POST", redirect: "manual", signal: AbortSignal.timeout(10_000),
    body: new URLSearchParams({
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer", assertion: await assertion(account, audience),
    }),
  });
  // A refusal has no id_token: reading it fails, and the caller of the entry gets a 503.
  const { id_token: value } = await response.json() as { id_token: string };
  const { exp } = JSON.parse(atob(value.split(".")[1].replaceAll("-", "+").replaceAll("_", "/"))) as { exp: number };
  return { value, until: exp * 1000 - MARGIN_MS };
}

const tokens = new Kept<string>();
const name = (account: ServiceAccount, audience: string) => `${audience} ${account.private_key_id}`;

export const idToken = (account: ServiceAccount, audience: string, ctx: Context) =>
  tokens.get(name(account, audience), () => exchange(account, audience), ctx);

/** Cloud Run has refused this token. A newer one that another request has fetched meanwhile stays. */
export const forgetToken = (account: ServiceAccount, audience: string, token: string) =>
  tokens.forget(name(account, audience), token);
