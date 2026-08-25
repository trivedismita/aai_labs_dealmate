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

export async function GET(req: NextRequest) {
  const backendBase = getBackendBase();
  const url = `${backendBase}/health${req.nextUrl.search}`;
  try {
    const res = await fetch(url, { cache: 'no-store' });
    const body = await res.arrayBuffer();
    return new NextResponse(body, {
      status: res.status,
      headers: {
        'content-type': res.headers.get('content-type') || 'application/json',
      },
    });
  } catch {
    return NextResponse.json({ status: 'down' }, { status: 502 });
  }
}
