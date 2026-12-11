import {Database} from './db';
import {message, news} from './content';
import {State} from './state';
import {encode} from './text';
const READY = '#ready#\r';
const block = (text:string) => '#message begin#\r' + encode(text).slice(0,503) + '#message end#\r';
export function accessCodeValid(code:string): boolean {
  code = code.toUpperCase();
  if (code.length < 12 || Array.from(code.slice(0,10)).some(c => c.charCodeAt(0)>255)) return false;
  const sum = Array.from(code.slice(0,10)).reduce((n,c) => n+c.charCodeAt(0),0);
  return code.slice(10,12) === (sum & 255).toString(16).toUpperCase().padStart(2,'0');
}
function reset(s:State) { s.buf=''; s.lines=[]; s.mode='idle'; console.warn('session input overflow', {sid:s.sid}); }
async function upload(db:Database, s:State) {
  if (!s.user) return;
  let lines:string[] = [];
  for (const line of [...s.lines, '#end mail#']) {
    if (line === '#sep#' || line === '#end mail#') {
      if (lines.length) {
        let to:string|undefined, subject:string|undefined;
        const body:string[] = [];
        for (const l of lines) {
          if (l.startsWith('To: ') && to === undefined) to=l.slice(4);
          else if (l.startsWith('Subject: ') && subject === undefined) subject=l.slice(9);
          else body.push(l);
        }
        while (body.length && !body[0].trim()) body.shift();
        while (body.length && !body[body.length-1].trim()) body.pop();
        await db.deliver(s.user,(to ?? '').trim(),(subject ?? '').trim(),body.join('\n'));
      }
      lines=[];
    } else lines.push(line);
  }
}
export async function process(s:State, data:string, db:Database, ip:string, response:number) {
  let output='', hangup=false;
  // Walk fragments so complete lines in a large exchange do not overflow buf.
  for (const c of data) {
    if (c !== '\r') {
      s.buf += c;
      if (s.buf.length > 2048) reset(s);
      continue;
    }
    const line=s.buf; s.buf='';
    if (line === '#bye#') { hangup=true; break; }
    if (s.mode !== 'idle') {
      const cadastro = s.mode === 'cadastro';
      if (line === (cadastro ? '#end cadastro#' : '#end mail#')) {
        if (cadastro) {
          const user=s.lines[4] ?? '', password=s.lines[5] ?? '', code=s.lines[6] ?? '';
          const result = accessCodeValid(code) ? await db.auth(user,password,ip) : {error:'codigo_invalido' as const};
          s.user = result.error ? null : user;
          output += block(message(user,result.error,result.created,true)) + READY;
        } else { await upload(db,s); output += READY; }
        s.mode='idle'; s.lines=[];
      } else if (!(cadastro ? ['#begin cadastro#','#item#'] : ['#begin mail#']).includes(line)) {
        s.lines.push(line);
        if (s.lines.reduce((n,l) => n+l.length+1,0)>16384) reset(s);
      }
      continue;
    }
    if (!line.startsWith('#') || !line.endsWith('#')) { console.warn('unexpected session line', {sid:s.sid}); continue; }
    const words=line.slice(1,-1).split(' '), user=words[1] ?? '';
    if (words[0] === 'id') {
      const result=await db.auth(user,words[2] ?? '',ip);
      s.user = result.error ? null : user;
      output += block(message(user,result.error,result.created)) + '#abril#\r' + READY;
    } else if (words[0] === 'senha') {
      const error=await db.change(user,words[2] ?? '',words[3] ?? '');
      output += block(error ? message(user,error) : `Senha de ${user} alterada com sucesso.`) + READY;
    } else if (line === '#get cadastro#' || line === '#get mail#') {
      s.mode=line === '#get cadastro#' ? 'cadastro' : 'upload'; s.lines=[]; output+=READY;
    } else if (line === '#send mail#') {
      const bodies=await db.download(s,response);
      output += bodies.length ? '#begin mail#\r'+bodies.join('#sep#\r')+'#end mail#\r'+READY : '#begin mail#\r#end mail#\r'+READY;
    } else if (words[0] === 'send' && words[1] === 'news') {
      const group=words[2] ?? '';
      output += `#begin news ${group}#\r` + news(group,group === '2' ? await db.names() : []).map(encode).join('#item#\r') + '#end news#\r' + READY;
    } else console.warn('unknown session command', {sid:s.sid});
  }
  return {output,hangup};
}
