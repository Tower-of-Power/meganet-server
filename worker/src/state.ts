export interface State {
  sid: string; user: string | null; mode: 'idle' | 'cadastro' | 'upload';
  buf: string; lines: string[]; resp: number;
}
const url64 = (s: string) => btoa(s).replace(/=/g,'').replace(/\+/g,'-').replace(/\//g,'_');
const from64 = (s: string) => atob(s.replace(/-/g,'+').replace(/_/g,'/'));
const bytes = (s: string) => Uint8Array.from(s, c => c.charCodeAt(0));
async function key(secret: string) {
  if (!secret) throw new Error('STATE_KEY is required');
  return crypto.subtle.importKey('raw', new TextEncoder().encode(secret), {name:'HMAC',hash:'SHA-256'}, false, ['sign','verify']);
}
export async function sign(state: State, secret: string): Promise<string> {
  const json = url64(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(state))));
  const signature = await crypto.subtle.sign('HMAC', await key(secret), new TextEncoder().encode(json));
  return json + '.' + url64(String.fromCharCode(...new Uint8Array(signature)));
}
export async function verify(token: string, secret: string): Promise<State> {
  const k = await key(secret);
  try {
    const parts = token.split('.');
    if (parts.length !== 2 || !await crypto.subtle.verify('HMAC', k, bytes(from64(parts[1])), new TextEncoder().encode(parts[0]))) throw Error();
    const s = JSON.parse(new TextDecoder().decode(bytes(from64(parts[0]))));
    if (typeof s.sid !== 'string' || !(s.user === null || typeof s.user === 'string') ||
        !['idle','cadastro','upload'].includes(s.mode) || typeof s.buf !== 'string' ||
        !Array.isArray(s.lines) || !s.lines.every((x:unknown) => typeof x === 'string') ||
        !Number.isSafeInteger(s.resp) || s.resp < 0) throw Error();
    return s;
  } catch { throw new BadRequest('invalid state'); }
}
export class BadRequest extends Error {}
