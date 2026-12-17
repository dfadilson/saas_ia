"use client";

import { useEffect } from "react";
import { api } from "@/lib/api";

// Public hosts we count. Anything else (localhost, the admin app host) is never counted.
const SITE_BY_HOST: Record<string, "zuxoia" | "cliente"> = {
  "zuxoia.iadeveloper.cloud": "zuxoia",
  "cliente.iadeveloper.cloud": "cliente",
  "clientes.iadeveloper.cloud": "cliente",
  "portal.iadeveloper.cloud": "cliente",
};
const BOT_PATTERN = /bot|crawl|spider|slurp|preview|lighthouse|headless|pagespeed|facebookexternalhit/i;
const SESSION_KEY = "zuxoia.visit.session";
const DAY_KEY = "zuxoia.visit.day";
const OPT_OUT_KEY = "zuxoia.visit.optout";

function readStorage(storage: Storage, key: string): string | null {
  try { return storage.getItem(key); } catch { return null; }
}
function writeStorage(storage: Storage, key: string, value: string | null) {
  try { if (value === null) storage.removeItem(key); else storage.setItem(key, value); } catch { /* storage blocked: counting still works, just less precisely */ }
}

/**
 * Anonymous visit counter. Sends only the site, the UTM labels and the referrer host, once per
 * browser session. "New visitor" means the first visit of the day in this browser (a local flag,
 * nothing identifying is sent or stored on the server).
 *
 * Opt out your own browser with ?notrack=1 (undo with ?notrack=0).
 */
export function SiteVisitTracker() {
  useEffect(() => {
    const site = SITE_BY_HOST[window.location.hostname.toLowerCase()];
    if (!site || BOT_PATTERN.test(navigator.userAgent) || navigator.webdriver) return;

    const params = new URLSearchParams(window.location.search);
    const notrack = params.get("notrack");
    if (notrack === "1") writeStorage(window.localStorage, OPT_OUT_KEY, "1");
    if (notrack === "0") writeStorage(window.localStorage, OPT_OUT_KEY, null);
    if (readStorage(window.localStorage, OPT_OUT_KEY) === "1") return;

    if (readStorage(window.sessionStorage, SESSION_KEY)) return; // already counted in this session
    writeStorage(window.sessionStorage, SESSION_KEY, "1");

    const today = new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD in the visitor's time zone
    const isNewVisitor = readStorage(window.localStorage, DAY_KEY) !== today;
    if (isNewVisitor) writeStorage(window.localStorage, DAY_KEY, today);

    let referrerHost = "";
    try { referrerHost = document.referrer ? new URL(document.referrer).hostname : ""; } catch { /* malformed referrer */ }

    void api.recordSiteVisit({
      site,
      utm_source: params.get("utm_source")?.slice(0, 60) || undefined,
      utm_campaign: params.get("utm_campaign")?.slice(0, 60) || undefined,
      referrer_host: referrerHost.slice(0, 253) || undefined,
      is_new_visitor: isNewVisitor,
    });
  }, []);
  return null;
}
