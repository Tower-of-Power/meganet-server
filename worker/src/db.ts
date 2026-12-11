import {hashPassword, matches, validPassword} from './password';
import {autoReply, bounce, dateParts, ErrorCode, reasons, welcome} from './content';
import {encode} from './text';
import {State} from './state';
interface User {name:string; display:string; pw_hash:string; pw_salt:string; pw_iter:number}
interface Mail {id:number; from_name:string; subject:string; body:string; created_at:number}
export const reserved = new Set('sugestoes abril shopping mailer-daemon postmaster admin root equipe meganet tectoy sysop'.split(' '));
export const specials = new Set(['sugestoes','abril','shopping']);
const DAY = 86400000;
export class Database {
  constructor(private db:D1Database) {}
  user(name:string) { return this.db.prepare('SELECT * FROM users WHERE name=?').bind(name.toLowerCase()).first<User>(); }
  mail(to:string, from:string, subject:string, body:string, now = Date.now()) {
    return this.db.prepare('INSERT INTO mails(to_user,from_name,subject,body,created_at) VALUES(?,?,?,?,?)').bind(to,from,subject,body,now);
  }
  async auth(display:string, password:string, ip:string): Promise<{error?:ErrorCode; created?:boolean}> {
    const name = display.toLowerCase();
    if (!/^[a-z0-9][a-z0-9._-]{0,19}$/i.test(display)) return {error:'nome_invalido'};
    if (reserved.has(name)) return {error:'nome_reservado'};
    if (!validPassword(password)) return {error:'senha_invalida'};
    const user = await this.user(name);
    if (user) {
      if (!await matches(password,user)) return {error:'senha_incorreta'};
      await this.db.prepare('UPDATE users SET last_login=? WHERE name=?').bind(Date.now(),name).run();
      return {};
    }
    const pw = await hashPassword(password), now = Date.now();
    const result = await this.db.batch([
      this.db.prepare(`INSERT INTO users(name,display,pw_hash,pw_salt,pw_iter,created_at,created_ip,last_login)
        SELECT ?,?,?,?,?,?,?,? WHERE (SELECT COUNT(*) FROM users WHERE created_ip=? AND created_at>=?)<5
        ON CONFLICT(name) DO NOTHING`).bind(name,display,pw.hash,pw.salt,pw.iterations,now,ip,now,ip,now-DAY),
      this.db.prepare(`INSERT INTO mails(to_user,from_name,subject,body,created_at)
        SELECT ?, 'equipe', 'Bem-vindo ao MEGA NET!', ?, ? WHERE changes()=1`).bind(name,welcome(display,name),now),
    ]);
    if (result[0].meta.changes) return {created:true};
    // Another request may have created this name while PBKDF2 was running.
    if (await this.user(name)) return this.auth(display,password,ip);
    return {error:'limite_contas'};
  }
  async change(name:string, old:string, next:string): Promise<ErrorCode|undefined> {
    if (reserved.has(name.toLowerCase())) return 'nome_reservado';
    const user = await this.user(name);
    if (!user) return 'usuario_desconhecido';
    if (!await matches(old,user)) return 'senha_antiga';
    if (!validPassword(next)) return 'senha_invalida';
    const pw = await hashPassword(next);
    await this.db.prepare('UPDATE users SET pw_hash=?,pw_salt=?,pw_iter=? WHERE name=?').bind(pw.hash,pw.salt,pw.iterations,user.name).run();
  }
  async names(): Promise<string[]> {
    const r = await this.db.prepare('SELECT display FROM users ORDER BY created_at DESC, rowid DESC LIMIT 20').all<{display:string}>();
    return r.results.map(u => u.display);
  }
  async deliver(from:string, to:string, subject:string, body:string) {
    const display = from;
    from = from.toLowerCase();
    const now = Date.now();
    // Atomic quota reservation survives mailbox deletion and concurrent uploads.
    const quota = await this.db.batch([
      this.db.prepare('DELETE FROM mail_sends WHERE created_at<?').bind(now-DAY),
      this.db.prepare(`INSERT INTO mail_sends(from_name,created_at) SELECT ?,? WHERE
        (SELECT COUNT(*) FROM mail_sends WHERE from_name=? AND created_at>=?)<50`).bind(from,now,from,now-DAY),
    ]);
    let reason: keyof typeof reasons | undefined;
    const address = to.trim().toLowerCase(), parts = address.split('@'), name = parts[0];
    if (!quota[1].meta.changes) reason = 'limite_diario';
    else if (!address) reason = 'em_branco';
    else if (parts.length > 2 || (parts.length === 2 && !['meganet.topemu.org','meganet.tectoy.com.br'].includes(parts[1]))) reason = 'fora_da_rede';
    else if (specials.has(name)) {
      await this.db.batch([this.mail(name,from,subject,body,now), this.mail(from,name,
        name === 'shopping' ? 'Pedido recebido' : `Re: ${subject || '(sem assunto)'}`,autoReply(name,display),now)]);
      return;
    } else if (!await this.user(name)) reason = 'desconhecido';
    else {
      const result = await this.db.prepare(`INSERT INTO mails(to_user,from_name,subject,body,created_at)
        SELECT ?,?,?,?,? WHERE (SELECT COUNT(*) FROM mails WHERE to_user=?)<100`).bind(name,from,subject,body,now,name).run();
      if (result.meta.changes) return;
      reason = 'caixa_cheia';
    }
    await this.mail(from,'MAILER-DAEMON','Mensagem não entregue',bounce(to,reason!,subject,body),now).run();
  }
  async acknowledge(sid:string, ack:number|null) {
    if (ack !== null) await this.db.prepare('DELETE FROM mails WHERE sent_sid=? AND sent_resp<=?').bind(sid,ack).run();
  }
  async download(state:State, response:number): Promise<string[]> {
    if (!state.user) return [];
    const rows = await this.db.prepare('SELECT * FROM mails WHERE to_user=? ORDER BY id LIMIT 4').bind(state.user.toLowerCase()).all<Mail>();
    const bodies:string[] = [], marks:D1PreparedStatement[] = [];
    let size = 0;
    for (const mail of rows.results) {
      const {data,hora} = dateParts(mail.created_at);
      const body = encode(`De: ${mail.from_name}\nData: ${data} ${hora}\nAssunto: ${mail.subject}\n\n${mail.body}`);
      if (size + body.length + 1 >= 20000) break;
      size += body.length + 1;
      bodies.push(body);
      marks.push(this.db.prepare('UPDATE mails SET sent_sid=?,sent_resp=? WHERE id=?').bind(state.sid,response,mail.id));
    }
    if (marks.length) await this.db.batch(marks);
    return bodies;
  }
}
