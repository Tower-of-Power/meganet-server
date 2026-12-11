export const WIDTH = 35;
const supported = new Set(Array.from('ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÓÔÕÚàáâãäåæçèéêëìíîóôõú'));
const replacements: Record<string, string> = {'#':'*','[':'(',']':')','{':'(','}':')','|':'!','\t':' '};
export function sanitizeChar(c: string): string {
  if (c in replacements) return replacements[c];
  if ((c >= ' ' && c <= '~') || supported.has(c)) return c;
  const base = c.normalize('NFKD')[0];
  return base && base >= ' ' && base <= '~' ? (replacements[base] ?? base) : '?';
}
export function wrap(text: string, width = WIDTH): string[] {
  const lines: string[] = [];
  for (const p of text.replace(/\r\n?/g, '\n').split('\n')) {
    const paragraph = Array.from(p, sanitizeChar).join('').trimEnd();
    if (!paragraph) { lines.push(''); continue; }
    // Python textwrap splits into alternating whitespace and non-whitespace chunks.
    const chunks = paragraph.match(/ +|[^ ]+/g)!;
    let first = true;
    while (chunks.length) {
      if (!first && /^ +$/.test(chunks[0])) chunks.shift();
      let line = '';
      while (chunks.length && line.length + chunks[0].length <= width) line += chunks.shift();
      if (chunks.length && chunks[0].length > width) {
        const room = width - line.length;
        line += chunks[0].slice(0, room);
        chunks[0] = chunks[0].slice(room);
      }
      line = line.trimEnd();
      if (line) lines.push(line);
      first = false;
    }
  }
  return lines;
}
export function encode(text: string): string {
  const body = wrap(text).join('\r');
  if (body.includes('#') || Array.from(body).some(c => c.charCodeAt(0) > 255)) throw new Error('invalid body');
  return body;
}
