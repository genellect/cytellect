/**
 * The identity statement: a compact JWS (EdDSA with Ed25519) that tells the hosted API which user, lab and role a
 * request comes from. It lasts five minutes, so someone who loses access is refused within that time although the API
 * does not ask this service on every request. User and lab are numbers: it holds no name and no e-mail address.
 */
import type { LabRole } from "./auth-store";
import { base64url } from "./http";

export const STATEMENT_SECONDS = 300;

export interface Signer { kid: string; key: CryptoKey }
export interface Identity { user: string; lab: string; role: LabRole }

/** The key is imported once per isolate and configured value. */
let imported: { secret: string; signer: Signer } | null = null;

/** Reads IDENTITY_SIGNING_KEY, an Ed25519 private JWK with a `kid`; null when it is missing or anything else. */
export async function readSigningKey(secret: string | undefined): Promise<Signer | null> {
  if (!secret) return null;
  if (imported?.secret === secret) return imported.signer;
  try {
    const { kty, crv, kid, x, d } = JSON.parse(secret) as Record<string, unknown>;
    if (kty !== "OKP" || crv !== "Ed25519" || typeof x !== "string" || typeof d !== "string"
      || typeof kid !== "string" || !/^[A-Za-z0-9._-]{1,64}$/.test(kid)) return null;
    const signer = { kid, key: await crypto.subtle.importKey("jwk", { kty, crv, x, d }, { name: "Ed25519" }, false, ["sign"]) };
    imported = { secret, signer };
    return signer;
  } catch {
    // The parser's message quotes the text it failed on, here the key: it goes no further.
    return null;
  }
}

const segment = (value: unknown) => base64url(new TextEncoder().encode(JSON.stringify(value)));

/** `expires_at` is the statement's `exp`: seconds since 1970, not the milliseconds of the database. */
export async function signIdentity(signer: Signer, environment: string, { user, lab, role }: Identity, now: number) {
  const iat = Math.floor(now / 1000), exp = iat + STATEMENT_SECONDS;
  const signed = `${segment({ alg: "EdDSA", kid: signer.kid })}.${segment({
    iss: "cytellect-relay", aud: `cytellect-api:${environment}`, sub: user, lab, role, iat, exp,
  })}`;
  const signature = await crypto.subtle.sign({ name: "Ed25519" }, signer.key, new TextEncoder().encode(signed));
  return { statement: `${signed}.${base64url(new Uint8Array(signature))}`, expires_at: exp };
}
