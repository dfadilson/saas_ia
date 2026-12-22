import type { NextRequest } from "next/server";

export const runtime = "nodejs";

const DEFAULT_INTERNAL_API_URL = "http://saas-core_fastapi:8000";
// cf-connecting-ip: the visitor's address set by Cloudflare. The API trusts it only because this proxy reaches it over the private network.
const FORWARDED_REQUEST_HEADERS = ["authorization", "content-type", "accept", "cf-connecting-ip"] as const;
const BODYLESS_METHODS = new Set(["GET", "HEAD"]);

type RouteContext = { params: Promise<{ path: string[] }> };

function internalApiUrl(): string {
  return (process.env.INTERNAL_API_URL?.trim() || DEFAULT_INTERNAL_API_URL).replace(/\/+$/, "");
}

function proxyError(detail: string, status: number): Response {
  return Response.json({ detail }, { status, headers: { "Cache-Control": "no-store" } });
}

async function forwardToInternalApi(request: NextRequest, context: RouteContext): Promise<Response> {
  const { path } = await context.params;

  let decodedSegments: string[];
  try {
    decodedSegments = path.map((segment) => decodeURIComponent(segment));
  } catch {
    return proxyError("Rota de proxy inválida.", 400);
  }
  if (decodedSegments.length === 0 || decodedSegments.some((segment) => !segment || segment === "." || segment === ".." || /[\\/?#]/.test(segment))) {
    return proxyError("Rota de proxy inválida.", 400);
  }

  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }

  const method = request.method.toUpperCase();
  let body: ArrayBuffer | undefined;
  if (!BODYLESS_METHODS.has(method)) {
    const bytes = await request.arrayBuffer();
    if (bytes.byteLength > 0) body = bytes;
  }

  const upstreamUrl = `${internalApiUrl()}/${path.join("/")}${request.nextUrl.search}`;

  let upstream: Response;
  try {
    upstream = await fetch(upstreamUrl, { method, headers, body, cache: "no-store" });
  } catch {
    return proxyError("Serviço de backend indisponível.", 502);
  }

  const responseHeaders = new Headers({ "Cache-Control": "no-store" });
  const contentType = upstream.headers.get("content-type");
  if (contentType) responseHeaders.set("content-type", contentType);
  const retryAfter = upstream.headers.get("retry-after");
  if (retryAfter) responseHeaders.set("retry-after", retryAfter);

  return new Response(upstream.body, { status: upstream.status, statusText: upstream.statusText, headers: responseHeaders });
}

export function GET(request: NextRequest, context: RouteContext) {
  return forwardToInternalApi(request, context);
}

export function HEAD(request: NextRequest, context: RouteContext) {
  return forwardToInternalApi(request, context);
}

export function POST(request: NextRequest, context: RouteContext) {
  return forwardToInternalApi(request, context);
}

export function PUT(request: NextRequest, context: RouteContext) {
  return forwardToInternalApi(request, context);
}

export function PATCH(request: NextRequest, context: RouteContext) {
  return forwardToInternalApi(request, context);
}

export function DELETE(request: NextRequest, context: RouteContext) {
  return forwardToInternalApi(request, context);
}

export function OPTIONS(request: NextRequest, context: RouteContext) {
  return forwardToInternalApi(request, context);
}
