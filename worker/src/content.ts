export type ErrorCode = 'nome_invalido'|'nome_reservado'|'senha_invalida'|'senha_incorreta'|'limite_contas'|'codigo_invalido'|'senha_antiga'|'usuario_desconhecido';
export function dateParts(ms = Date.now()) {
  const p = new Intl.DateTimeFormat('pt-BR', {timeZone:'America/Sao_Paulo',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(ms);
  const get = (t: string) => p.find(x => x.type === t)!.value;
  return {data:`${get('day')}/${get('month')}/${get('year')}`, hora:`${get('hour')}:${get('minute')}`};
}
export function message(user: string, error?: ErrorCode, created = false, cadastro = false): string {
  const errors: Record<ErrorCode,string> = {
    nome_invalido:'ERRO: nome inválido.\nUse de 1 a 20 letras ou números, sem acentos. Pode ter ponto, hífen e sublinhado.',
    nome_reservado:`ERRO: o nome ${user} é reservado.\nEscolha outro nome.`,
    senha_invalida:'ERRO: senha inválida.\nUse de 1 a 20 caracteres, sem espaços.',
    senha_incorreta:cadastro ? `ERRO: o nome ${user} já existe no MEGA NET.\nEscolha outro nome.` : `ERRO: senha incorreta para ${user}.\nSe este nome não é seu, escolha outro.`,
    limite_contas:'ERRO: muitas contas criadas a partir desta conexão hoje.\nTente novamente amanhã.',
    codigo_invalido:'ERRO: código de acesso inválido.\nConfira o número na etiqueta do cartucho.',
    senha_antiga:'ERRO: a senha antiga não confere.',
    usuario_desconhecido:`ERRO: usuário ${user} não encontrado.`,
  };
  if (error) return errors[error];
  if (created) return `Olá, ${user}!\nSua conta foi criada agora.\nGuarde bem a sua senha: ela não pode ser recuperada.\nBem-vindo ao MEGA NET!`;
  if (cadastro) return `Cadastro de ${user} confirmado.\nBem-vindo de volta ao MEGA NET!`;
  const {data,hora} = dateParts();
  return `Olá, ${user}!\nConexão em ${data} às ${hora}.\nBem-vindo de volta ao MEGA NET.`;
}
export const welcome = (user:string, name:string) => `Olá, ${user}!\n\nSua conta no MEGA NET foi criada. Seu endereço é ${name}@meganet.topemu.org.\n\nPara mandar uma mensagem a outro usuário, escreva só o nome dele no campo Para. A Lista Mega Net, no grupo Internet, mostra quem chegou por último.\n\nBoa viagem pela rede!\nEquipe MEGA NET`;
export const reasons = {
  desconhecido:'usuário desconhecido neste servidor', fora_da_rede:'endereço fora do MEGA NET (o correio é só interno)',
  em_branco:'destinatário em branco', limite_diario:'limite diário de 50 mensagens atingido', caixa_cheia:'caixa postal do destinatário cheia',
};
export const bounce = (to:string, reason:keyof typeof reasons, subject:string, body:string) => `Sua mensagem não pôde ser entregue.\n\nDestinatário: ${to}\nMotivo: ${reasons[reason]}\n\n--- Mensagem original ---\nAssunto: ${subject}\n\n${body.slice(0,600)}`;
export function autoReply(to:string, user:string): string {
  if (to === 'sugestoes') return `Olá, ${user}!\n\nRecebemos a sua sugestão. Obrigado por ajudar a fazer o MEGA NET cada vez melhor!\n\nEquipe MEGA NET`;
  if (to === 'abril') return `Olá, ${user}!\n\nSua mensagem chegou à redação da revista. Obrigado por escrever!\n\nRedação`;
  return `Olá, ${user}!\n\nRecebemos o seu pedido de compra. Este MEGA NET é uma reconstrução: nenhum produto será enviado e nada será cobrado.\n\nObrigado pela preferência!\nMEGA NET Shopping`;
}
export function news(group:string, names:string[]): string[] {
  switch(group) {
    case '1': return ['TEC TOY NEWS\n\nEm breve: novidades, dicas e o Sega Club.','DICAS\n\nEsta seção ainda não tem conteúdo.'];
    case '2': return ['INTERNET\n\nEsta seção ainda não tem conteúdo.', 'LISTA MEGA NET\n\nQuem chegou por último:\n\n' + (names.length ? names.join('\n') : 'Ainda não há ninguém. Seja o primeiro!') + '\n\nMande uma mensagem e faça novos amigos!'];
    case '3': return ['REVISTA ELETRÔNICA\n\nEsta seção ainda não tem conteúdo.'];
    case '4': return ['NOVIDADES\n\nO MEGA NET está de volta! Mande uma mensagem para você mesmo para testar o correio.','PROMOÇÕES\n\nEsta seção ainda não tem conteúdo.','AJUDA\n\nPara ler suas mensagens entre na opção RECEBER quando houver um ícone de carta na tela.','PEDIDO DE COMPRA\nProduto:\nQuantidade:\nNome:\nTelefone:\n'];
    default: return [''];
  }
}
