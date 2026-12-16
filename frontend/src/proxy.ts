import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { AUTH_COOKIE_OPTIONS } from "@/lib/supabase/cookie-options";
import { getSupabasePublicEnv } from "@/lib/supabase/env";

export async function proxy(request: NextRequest) {
  const rawHost = request.headers.get("x-forwarded-host") ?? request.headers.get("host") ?? request.nextUrl.host;
  const host = rawHost.split(",")[0].trim().toLowerCase().replace(/:\d+$/, "").replace(/\.$/, "");
  const path = request.nextUrl.pathname;
  const local = host === "localhost" || host === "127.0.0.1";
  const knownHost = ["zuxoia.iadeveloper.cloud", "clientes.iadeveloper.cloud", "cliente.iadeveloper.cloud", "portal.iadeveloper.cloud", "app.iadeveloper.cloud"].includes(host);
  if (!local && !knownHost) return NextResponse.redirect("https://zuxoia.iadeveloper.cloud/");

  // Internal API proxy must bypass host-specific page redirects on every known host.
  if (path === "/api-proxy" || path.startsWith("/api-proxy/")) return NextResponse.next();

  if (!local && host === "zuxoia.iadeveloper.cloud") {
    if (path === "/") return NextResponse.rewrite(new URL("/vitrine", request.url));
    if (["/vitrine", "/icon.svg", "/robots.txt", "/sitemap.xml"].includes(path)) return NextResponse.next();
    return NextResponse.redirect(new URL("/", request.url));
  }
  if (!local && ["clientes.iadeveloper.cloud", "cliente.iadeveloper.cloud", "portal.iadeveloper.cloud"].includes(host) && path.startsWith("/platform")) {
    return NextResponse.redirect(new URL("/dashboard", request.url));
  }
  if (!local && host === "app.iadeveloper.cloud") {
    if (path === "/") return NextResponse.redirect(new URL("/platform/tenants", request.url));
    if (!(path === "/login" || path === "/platform" || path.startsWith("/platform/"))) {
      return NextResponse.redirect(new URL("/platform/tenants", request.url));
    }
  }

  let response = NextResponse.next({ request });
  const { url, key } = getSupabasePublicEnv();
  const supabase = createServerClient(url, key, {
    cookieOptions: AUTH_COOKIE_OPTIONS,
    auth: { flowType: "pkce" },
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll(cookiesToSet, headers) {
        cookiesToSet.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        cookiesToSet.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
        Object.entries(headers).forEach(([name, value]) => response.headers.set(name, value));
      },
    },
  });

  if (!(local || ["clientes.iadeveloper.cloud", "cliente.iadeveloper.cloud", "portal.iadeveloper.cloud", "app.iadeveloper.cloud"].includes(host))) {
    return response;
  }
  await supabase.auth.getClaims();
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)"],
};
