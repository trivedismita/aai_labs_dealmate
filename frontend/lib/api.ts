export function buildApiUrl(path: string) {
  const defaultBaseUrl = process.env.NODE_ENV === 'development' ? 'http://localhost:8000' : '';
  const baseUrl = (process.env.NEXT_PUBLIC_API_BASE || defaultBaseUrl).replace(/\/$/, '');
  return `${baseUrl}${path}`;
}
