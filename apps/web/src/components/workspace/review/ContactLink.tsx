import {CLOUD_MODE} from "@/lib/api";
import {CONTACT_URL} from "@/lib/site";

/** The way to get in touch, beside a text of the Web service that asks for it (lib/cloud-messages.ts). */
export function ContactLink({text}: {text: string}) {
  return CLOUD_MODE && text.includes("お問い合わせください") ? <> <a href={CONTACT_URL} target="_blank" rel="noopener noreferrer">お問い合わせ</a></> : null;
}
