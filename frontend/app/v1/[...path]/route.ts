import { NextRequest, NextResponse } from 'next/server';

function getBackendBase(): string {
  const candidates = [
    process.env.NEXT_PUBLIC_API_BASE,
    process.env.API_BASE,
    process.env.API_BASE_INTERNAL,
    process.env.INTERNAL_API_BASE,
  ];
  for (const c of candidates) {
    if (c && c.trim()) return c.trim().replace(/\/$/, '');
  }
  return 'http://localhost:8000';
}

async function proxyRequest(req: NextRequest, path: string[]) {
  const backendBase = getBackendBase();
  const joinedPath = path.join('/');
  const search = req.nextUrl.search;
  const url = `${backendBase}/v1/${joinedPath}${search}`;

  // Forward headers, but strip host, content-length etc.
  const headers = new Headers();
  const cookie = req.headers.get('cookie');
  if (cookie) headers.set('cookie', cookie);
  const contentType = req.headers.get('content-type');
  if (contentType) headers.set('content-type', contentType);
  const csrf = req.headers.get('x-csrf-token') || req.headers.get('X-CSRF-Token');
  if (csrf) headers.set('X-CSRF-Token', csrf);

  const method = req.method;
  let body: BodyInit | undefined = undefined;
  if (method !== 'GET' && method !== 'HEAD') {
    try {
      const buf = await req.arrayBuffer();
      if (buf.byteLength > 0) body = buf as any;
    } catch {}
  }

  let backendRes: Response;
  try {
    backendRes = await fetch(url, {
      method,
      headers,
      body,
      cache: 'no-store',
      redirect: 'manual',
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    console.warn(`[proxy] backend unreachable ${url}: ${msg}`);
    return NextResponse.json({ error: { message: 'Backend unreachable' } }, { status: 502 });
  }

  // Read body as arrayBuffer to preserve whatever backend sent
  const resBody = await backendRes.arrayBuffer();

  const response = new NextResponse(resBody, {
    status: backendRes.status,
    statusText: backendRes.statusText,
  });

  // Forward relevant headers, and parse Set-Cookie properly via NextResponse cookies API
  const contentTypeRes = backendRes.headers.get('content-type');
  if (contentTypeRes) response.headers.set('content-type', contentTypeRes);

  // Handle Set-Cookie: backend may send multiple set-cookie headers
  // fetch's Headers.get('set-cookie') may combine, so use getSetCookie if available
  const setCookieHeaders: string[] = [];
  // @ts-ignore - getSetCookie is available in Node 18+ undici
  if (typeof (backendRes.headers as any).getSetCookie === 'function') {
    setCookieHeaders.push(...(backendRes.headers as any).getSetCookie());
  } else {
    const sc = backendRes.headers.get('set-cookie');
    if (sc) setCookieHeaders.push(sc);
  }

  for (const sc of setCookieHeaders) {
    // Parse cookie attributes and set via NextResponse
    // Simple parse: split by ';' first part is name=value
    try {
      const parts = sc.split(';').map((p) => p.trim());
      const [nameValue, ...attrParts] = parts;
      const eqIdx = nameValue.indexOf('=');
      if (eqIdx === -1) continue;
      const name = nameValue.slice(0, eqIdx).trim();
      const value = nameValue.slice(eqIdx + 1).trim();

      const attrs: Record<string, string> = {};
      for (const attr of attrParts) {
        const [k, ...vParts] = attr.split('=');
        attrs[k.toLowerCase()] = vParts.join('=');
      }

      // Determine options
      const options: any = {
        path: attrs['path'] || '/',
        // Don't set domain — let it default to current host (localhost:3000) so cookie sticks
        sameSite: (attrs['samesite'] as any) || 'lax',
        secure: false, // force non-secure for local dev HTTP; backend may have secure flag but we want http to work
        httpOnly: sc.toLowerCase().includes('httponly'),
      };
      if (attrs['max-age']) {
        const maxAge = parseInt(attrs['max-age'], 10);
        if (!isNaN(maxAge)) options.maxAge = maxAge;
      }
      if (attrs['expires']) {
        try {
          options.expires = new Date(attrs['expires']);
        } catch {}
      }

      // Override secure to false for localhost dev so cookie is sent over http
      // If request is https (x-forwarded-proto), allow secure
      const proto = req.headers.get('x-forwarded-proto') || req.nextUrl.protocol.replace(':', '');
      if (proto === 'https') {
        options.secure = true;
      } else {
        options.secure = false;
      }

      response.cookies.set(name, value, options);
    } catch {
      // Fallback: set raw header
      response.headers.append('set-cookie', sc);
    }
  }

  return response;
}

export async function GET(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  return proxyRequest(req, path);
}
export async function POST(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  return proxyRequest(req, path);
}
export async function PUT(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  return proxyRequest(req, path);
}
export async function DELETE(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  return proxyRequest(req, path);
}
export async function PATCH(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  return proxyRequest(req, path);
}
export async function OPTIONS(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  return proxyRequest(req, path);
}
