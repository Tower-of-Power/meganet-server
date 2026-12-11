const hex = (b: Uint8Array) => Array.from(b, n => n.toString(16).padStart(2, '0')).join('');
const unhex = (s: string) => Uint8Array.from(s.match(/../g)!, n => parseInt(n, 16));
export const validPassword = (p: string) => p.length >= 1 && p.length <= 20 && !/\s/.test(p);
async function derive(password: string, salt: string, iterations: number): Promise<ArrayBuffer> {
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(password), 'PBKDF2', false, ['deriveBits']);
  return crypto.subtle.deriveBits({name:'PBKDF2', hash:'SHA-256', salt:unhex(salt), iterations}, key, 256);
}
export async function hashPassword(password: string) {
  const salt = hex(crypto.getRandomValues(new Uint8Array(16)));
  return {salt, iterations:10000, hash:hex(new Uint8Array(await derive(password, salt, 10000)))};
}
export async function matches(password: string, user: {pw_salt:string; pw_iter:number; pw_hash:string}) {
  const key = await crypto.subtle.importKey('raw', await derive(password, user.pw_salt, user.pw_iter), {name:'HMAC', hash:'SHA-256'}, false, ['sign']);
  // Verify with WebCrypto instead of comparing password-derived strings.
  const expected = await crypto.subtle.importKey('raw', unhex(user.pw_hash), {name:'HMAC', hash:'SHA-256'}, false, ['verify']);
  return crypto.subtle.verify('HMAC', expected, await crypto.subtle.sign('HMAC', key, new Uint8Array()), new Uint8Array());
}
