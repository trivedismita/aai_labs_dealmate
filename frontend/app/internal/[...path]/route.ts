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

async function proxy(req: NextRequest, path: string[]) {
  const backendBase = getBackendBase();
  const url = `${backendBase}/internal/${path.join('/')}${req.nextUrl.search}`;
  const headers = new Headers();
  const cookie = req.headers.get('cookie');
  if (cookie) headers.set('cookie', cookie);
  const ct = req.headers.get('content-type');
  if (ct) headers.set('content-type', ct);
  const csrf = req.headers.get('x-csrf-token') || req.headers.get('X-CSRF-Token');
  if (csrf) headers.set('X-CSRF-Token', csrf);

  let body: BodyInit | undefined;
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    try {
      const buf = await req.arrayBuffer();
      if (buf.byteLength) body = buf as any;
    } catch {}
  }

  try {
    const res = await fetch(url, { method: req.method, headers, body, cache: 'no-store' });
    const resBody = await res.arrayBuffer();
    const response = new NextResponse(resBody, { status: res.status });
    const ctype = res.headers.get('content-type');
    if (ctype) response.headers.set('content-type', ctype);
    return response;
  } catch {
    return NextResponse.json({ error: 'Backend unreachable' }, { status: 502 });
  }
}

export async function GET(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
export async function POST(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
export async function PUT(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
export async function DELETE(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
