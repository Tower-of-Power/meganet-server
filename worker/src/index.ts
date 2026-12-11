import {BadRequest, sign, verify, State} from './state';
import {process} from './session';
import {Database} from './db';
const json = (body:unknown, status=200) => Response.json(body,{status});
export default {
  async fetch(request:Request, env:Env): Promise<Response> {
    try {
      const path=new URL(request.url).pathname;
      if (!['/','/v1/health','/v1/exchange'].includes(path)) return json({error:'not found'},404);
      if (request.method !== (path === '/v1/exchange' ? 'POST' : 'GET')) return json({error:'method not allowed'},405);
      if (path === '/') return new Response('Servidor MEGA NET para emuladores.\n',{headers:{'Content-Type':'text/plain; charset=utf-8'}});
      if (path === '/v1/health') return json({ok:true,service:'meganet',v:1});
      let body;
      try { body=await request.json(); } catch { throw new BadRequest('bad JSON'); }
      if (!body || typeof body !== 'object') throw new BadRequest('bad request');
      const b=body as Record<string,unknown>;
      if (b.v !== 1) throw new BadRequest('unsupported version');
      if (!(b.state === null || typeof b.state === 'string') || !(b.acked === null || (Number.isSafeInteger(b.acked) && (b.acked as number)>=0)) || typeof b.data !== 'string') throw new BadRequest('bad request');
      let data:string;
      try {
        if (!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(b.data)) throw Error();
        data=atob(b.data);
      } catch { throw new BadRequest('bad base64'); }
      const s:State = b.state === null ? {sid:crypto.randomUUID(),user:null,mode:'idle',buf:'',lines:[],resp:0} : await verify(b.state as string,env.STATE_KEY);
      const db=new Database(env.DB), response=s.resp+1;
      await db.acknowledge(s.sid,b.acked as number|null);
      const {output,hangup}=await process(s,data,db,request.headers.get('CF-Connecting-IP') ?? 'unknown',response);
      s.resp=response;
      return json({state:await sign(s,env.STATE_KEY),response,data:btoa((b.state === null ? '#bemvindo#\r#ready#\r' : '')+output),hangup});
    } catch (error) {
      if (error instanceof BadRequest) return json({error:error.message},400);
      console.error('exchange failed',error);
      return json({error:'internal'},500);
    }
  },
} satisfies ExportedHandler<Env>;
