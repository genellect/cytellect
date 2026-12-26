/**
 * WebSessions: all that the entry Worker of the Web service may ask of this Worker, over a Service Binding with
 * `entrypoint = "WebSessions"`. A named entrypoint has no public address.
 *
 * Every method of this class can be called through the binding, also one that TypeScript calls private: a helper's
 * name must start with `#`.
 */
import { WorkerEntrypoint } from "cloudflare:workers";
import { D1AuthStore } from "./auth-store";
import { googleFinish, googleStart, type GoogleContext } from "./google-login";
import type { Env } from "./index";
import { configuredMailer } from "./mail";
import { webEnd, webIdentity, webLogout, webMe, type WebClient } from "./web-sessions";

export class WebSessions extends WorkerEntrypoint<Env> {
  /** Where the browser goes to sign in with Google, and what it keeps until it is back. */
  googleStart() {
    return googleStart(this.#context());
  }

  /** Exchanges what Google sent back for a session, for a person who is registered. */
  googleFinish(input: { code: string; nonce: string; verifier: string }, client: WebClient) {
    return googleFinish(this.#context(), input, client);
  }

  /** Who the session belongs to; 401 once the person or the lab has lost access. */
  me(session: string) {
    return webMe(this.#context(), session);
  }

  logout(session: string) {
    return webLogout(this.#context(), session);
  }

  /** Ends the session with this hash: the one that a new sign-in in the same browser takes the place of. */
  end(hash: string) {
    return webEnd(this.#context(), hash);
  }

  /** The signed statement for the hosted API. */
  identity(session: string) {
    return webIdentity(this.#context(), session);
  }

  #context(): GoogleContext {
    return {
      env: this.env, auth: new D1AuthStore(this.env.DB), mailer: configuredMailer(this.env), now: Date.now(),
      environment: this.env.WEB_ENVIRONMENT, signingKey: this.env.IDENTITY_SIGNING_KEY,
      // Part of the shared context; only the GPU gateway uses them.
      clock: Date.now, gpuFetcher: (input, init) => fetch(input, init),
      googleFetcher: (input, init) => fetch(input, init),
    };
  }
}
