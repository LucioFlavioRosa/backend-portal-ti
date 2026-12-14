/* Funções de regra copiadas do protótipo v55 (template.html), 05/11/2026.
   REFERÊNCIA DE COMPORTAMENTO, não código a portar linha a linha.
   Onde este arquivo e REGRAS-DE-NEGOCIO.md divergirem, vale o .md e a divergência vira pendência. */

/* ---- regNat ---- */
function regNat(a) {
  if (!a.campo) return { r: '', falta: 'Responda se ele conversa com equipamentos de campo.' };
  if (a.campo === 'ns') return { r: '', confirmar: 'conexão com campo a confirmar' };
  if (a.campo === 'sinais' || a.campo === 'supervisorio') return { r: 'automacao_to', porque: 'conversa com equipamentos de campo' };
  if (!a.dentro) return { r: '', falta: 'Responda se ele funciona dentro de outro sistema.' };
  if (a.dentro === 'ns') return { r: '', confirmar: 'se roda dentro de outro sistema' };
  if (a.dentro === 'sim') {
    if (!a.pai) return { r: '', falta: 'Escolha o sistema principal.' };
    if (!a.quemDentro) return { r: '', falta: 'Diga quem fez esta parte.' };
    if (a.quemDentro === 'ns') return { r: '', confirmar: 'quem fabricou esta parte', pai: a.pai };
    if (a.quemDentro === 'mesmo') return { r: 'modulo', pai: a.pai, porque: 'roda dentro do sistema principal e é do mesmo fabricante' };
    if (a.quemDentro === 'outro') return { r: 'extensao', pai: a.pai, sub: 'terceiro', porque: 'roda dentro do sistema principal e é de outro fornecedor' };
    const p = byId[a.pai];
    return p && p.nat && p.nat.r === 'desenvolvida' ? { r: 'desenvolvida', parte: a.pai, porque: 'é parte de uma solução da própria Aegea' } : { r: 'extensao', pai: a.pai, sub: 'aegea', porque: 'é uma customização da Aegea dentro de um produto de mercado' };
  }
  if (!a.uso) return { r: '', falta: 'Escolha o uso principal.' };
  if (a.uso === 'ns') return { r: '', confirmar: 'uso principal' };
  if (a.uso === 'b' || a.uso === 'c' || a.uso === 'g') return { r: 'componente', porque: 'serve a outros sistemas ou à própria TI' };
  if (a.uso === 'd') return { r: 'dados', porque: 'é consultado para acompanhar ou decidir, com dados de outros sistemas' };
  if (!a.quem) return { r: '', falta: 'Diga quem construiu o item.' };
  if (a.quem === 'ns') return { r: '', confirmar: 'fabricante' };
  const nosso = AEGEA.includes(a.quem);
  if (a.uso === 'a') return nosso ? { r: 'automacao', porque: 'roda sozinho e foi construído para a Aegea' } : { r: 'produto_mercado', porque: a.quem === 'livre' ? 'é uma automação pronta de software livre' : 'é um serviço de automação comprado pronto' };
  return nosso ? { r: 'desenvolvida', porque: 'pessoas trabalham nele e ele foi construído para a Aegea' } : { r: 'produto_mercado', porque: a.quem === 'livre' ? 'pessoas trabalham nele e ele é software livre de terceiros' : 'pessoas trabalham nele e ele é comprado de um fornecedor' };
}

/* ---- depthFor ---- */
function depthFor(yes) { return yes <= 1 ? 'basica' : yes === 2 ? 'intermediaria' : 'profunda'; }

/* ---- derivados ---- */
function derivados(s) {
  const d = {}, tri = s.triagem ? s.triagem.resp : [], ans = (s.nat && s.nat.ans) || {};
  const declarada = i => s.triagem && s.triagem.origem && s.triagem.origem[i] && s.triagem.origem[i].tipo === 'declarada'; /* só o que uma pessoa respondeu, nunca o padrão da carga */
  if (tri[1] === 0 && declarada(1)) d.s1 = ['Não', 'Registro'];
  const G = { fornecedor: 'Fornecedor do produto', compartilhada: 'Área de negócio + TI', isolada: 'A própria área de negócio' };
  if (G[s.gestao]) d.o2 = [G[s.gestao], 'Registro'];
  const C = { ti: 'Time interno da Aegea', fabrica: 'Fábrica de software contratada' };
  if (C[ans.quem]) d.c2 = [C[ans.quem], 'Registro'];
  if (soSaasHost(s) && s.f && s.f.hostConf !== false) ['i11', 'i4', 'i5'].forEach(k => { d[k] = [SAAS_RESP, 'Onde roda']; });
  return d;
}

/* ---- aplicaDerivados ---- */
function aplicaDerivados(s) {
  if (!s || s.tipo !== 'sistema' || !s.profundidade) return;
  s.answers = s.answers || {}; s.ansSrc = s.ansSrc || {}; s.deriv = s.deriv || {};
  const d = derivados(s), todas = STEPS.flatMap(st => st.qs);
  Object.keys(s.deriv).forEach(k => { if (s.answers[k] === s.deriv[k] && (!d[k] || d[k][0] !== s.deriv[k])) { delete s.answers[k]; delete s.ansSrc[k]; delete s.deriv[k]; } });
  Object.entries(d).forEach(([k, [v, src]]) => { const q = todas.find(x => x.id === k); if (!q || naQ(s, q)) return;
    if (!isAns(s, k) || s.deriv[k] === s.answers[k]) { s.answers[k] = v; s.ansSrc[k] = src; s.deriv[k] = v; } });
}

/* ---- reaproveita ---- */
function reaproveita(s, q) {
  const tri = s.triagem ? s.triagem.resp : [], ans = (s.nat && s.nat.ans) || {}, dica = t => { q.hint = t + (q.hint ? ' ' + q.hint : ''); };
  if (q.id === 's1' && tri[1] === 1 && s.triagem.origem && s.triagem.origem[1] && s.triagem.origem[1].tipo !== 'padrao') { q.opts = q.opts.filter(o => o !== 'Não'); dica('No registro você disse que ele guarda dados pessoais: falta só dizer o tipo.'); }
  if (q.id === 'o2' && s.gestao === 'ti') q.opts = q.opts.filter(o => o !== 'A própria área de negócio');
  if (q.id === 'o4' && ans.fornecedor) dica(`Fornecedor informado no registro: ${ans.fornecedor}. Complete com o tipo de contrato e o contato.`);
  if (q.id === 'b1' && (s.abr || []).length) dica(`Áreas informadas no registro: ${s.abr.join(', ')}. Diga quem mais usa (diretoria, comitês, relatórios externos).`);
  if (q.id === 'i2') { const t = resumoImpacto(s); if (t) dica(`Já registrado na Camada 2: ${t}. Aqui, descreva o efeito prático (ex.: clientes sem atendimento).`); }
  if ((s.deriv || {})[q.id] && s.answers[q.id] === s.deriv[q.id]) dica(`Preenchida a partir ${s.ansSrc[q.id] === 'Onde roda' ? 'de “Onde roda: SaaS do fornecedor” (Camada 1)' : 'das respostas do registro'}. Corrija se não for o caso.`);
  return q;
}

/* ---- qFor ---- */
function qFor(s, q) { const g = Q_GEST[q.id] || {}, nh = s.nat && NAT_HINT[s.nat.r] && NAT_HINT[s.nat.r][q.id]; return reaproveita(s, Object.assign({}, q, g.q && g.q[s.gestao] ? { q: g.q[s.gestao] } : {}, g.hint && g.hint[s.gestao] ? { hint: g.hint[s.gestao] } : nh ? { hint: nh } : {})); }

/* ---- conflitos ---- */
function conflitos(v) {
  const out = [], tri = v._tri || [], ev = triPre(v);
  ev.forEach((e, i) => {
    if (!e || !e.strong || tri[i] === undefined || tri[i] === null || tri[i] === 'ns' || tri[i] === e.v) return;
    const disse = tri[i] === 1 ? 'Sim' : 'Não';
    const opts = [{ l: `Responder “${e.v ? 'Sim' : 'Não'}” na pergunta ${i + 1}`, tri: [i, e.v] }];
    if (i === 0 && e.campo === 'criticidade') opts.push({ l: `Corrigir criticidade para ${e.v ? 'Média' : 'Alta'}`, patch: { crit: e.v ? 'Média' : 'Alta' } });
    out.push({ id: 'tri' + i, step: -1, titulo: `Triagem, pergunta ${i + 1} × ${e.campo}`, msg: `A pergunta “${TRIAGEM_Q[i]}” está como <b>${disse}</b>, mas ${esc(e.txt)} <span class="font-mono text-[11px]">[${esc(e.src)}]</span>.`, sig: `${i}|${tri[i]}|${e.txt}`, opts });
  });
  const crit = v.f.crit, bc = CRIT_BUCKET[crit], bt = tolBucket(hrs(v.tol));
  if (bc != null && bt != null && bc !== bt && !(bc === 1 && bt === 2)) {
    out.push({ id: 'crit-tol', step: 0, titulo: 'Criticidade × tolerância à parada', sig: `${crit}|${v.tol}`,
      msg: `Criticidade <b>${esc(crit)}</b> <span class="font-mono text-[11px]">[${esc(v.critSrc || 'Inventário')}]</span> significa ${BUCKET_TXT[bc]}, mas a tolerância à parada é <b>${esc(v.tol)}</b> <span class="font-mono text-[11px]">[${esc(v.tolSrc || 'Inventário')}]</span>.`,
      opts: [{ l: `Ajustar criticidade para ${CRIT_FOR[bt]}`, patch: { crit: CRIT_FOR[bt] } }, { l: `Ajustar tolerância para ${TOL_FOR[bc]}`, patch: { tol: TOL_FOR[bc] } }] });
  }
  const o2 = (v.answers || {}).o2, g = v.gestao;
  const G_CONFL = { ti: ['A própria área de negócio'], fornecedor: ['Equipe interna da Aegea', 'AMS (sustentação terceirizada)'], isolada: ['AMS (sustentação terceirizada)', 'Fornecedor do produto', 'Misto: interna + terceiros'] };
  const G_SUG = { ti: 'Equipe interna da Aegea', compartilhada: 'Área de negócio + TI', fornecedor: 'Fornecedor do produto', isolada: 'A própria área de negócio' };
  const G_DE = { 'Equipe interna da Aegea': 'ti', 'AMS (sustentação terceirizada)': 'ti', 'Misto: interna + terceiros': 'ti', 'Fornecedor do produto': 'fornecedor', 'Área de negócio + TI': 'compartilhada', 'A própria área de negócio': 'isolada' };
  if (g && v.f && v.f.gestaoConf && o2 && (G_CONFL[g] || []).includes(o2))
    out.push({ id: 'gest-o2', step: 2, titulo: 'Modelo de gestão × quem sustenta', sig: `${g}|${o2}`,
      msg: `O modelo de gestão é <b>${esc(GESTAO[g].l)}</b> <span class="font-mono text-[11px]">[Camada 1]</span>, mas “Quem sustenta no dia a dia?” está como <b>${esc(o2)}</b> <span class="font-mono text-[11px]">[${esc((v.ansSrc || {}).o2 || 'Plataforma')}]</span>.`,
      opts: [{ l: `Mudar quem sustenta para “${G_SUG[g]}”`, ans: { o2: G_SUG[g] } }, { l: `Mudar o modelo para “${GESTAO[G_DE[o2]].l}”`, patch: { gestao: G_DE[o2] } }] });
  const q = (v.q2 || {})['Tempo até virar problema'];
  if (q && v.tol && v.tolSrc !== 'Q2' && tolBucket(hrs(q)) != null && tolBucket(hrs(q)) !== tolBucket(hrs(v.tol))) {
    out.push({ id: 'tol-q2', step: 0, titulo: 'Tolerância à parada: inventário × Q2', sig: `${v.tol}|${q}`,
      msg: `O inventário registra <b>${esc(v.tol)}</b> <span class="font-mono text-[11px]">[${esc(v.tolSrc || 'Inventário')}]</span>; o Q2 do responsável diz “${esc(q.slice(0, 110))}${q.length > 110 ? '…' : ''}” <span class="font-mono text-[11px]">[Q2]</span>. Pela regra da planilha, o Q2 prevalece.`,
      opts: [{ l: `Usar o Q2: ${tolLabel(hrs(q))}`, patch: { tol: tolLabel(hrs(q)), tolSrc: 'Q2' } }] });
  }
  return out;
}

/* ---- seloInfo ---- */
function seloInfo(s) {
  const z = s.selo;
  if (!z || z.estado !== 'aprovado') return { st: 'nunca', motivos: [] };
  const m = (z.quebras || []).map(q => `${q.txt} · ${q.quando}`);
  const ab = abertas(s); if (ab.length) m.push(`Divergência entre fontes em aberto: ${ab.map(c => c.titulo).join('; ')}`);
  const vence = addMeses(z.emIso, SELO_MESES(s)); if (vence < HOJE) m.push(`Prazo de renovação vencido em ${fmtData(vence)}`);
  Object.entries(s.excecoes || {}).forEach(([id, e]) => { const c = compById(id); if (c && isoD(e.ate) < HOJE && isoD(e.ate) > isoD(z.emIso)) m.push(`Exceção de ${compNome(c)} venceu em ${fmtIso(e.ate)}`); });
  (compNA(s) ? [] : s.comps || []).forEach(x => { const c = compById(x.id); if (!c || x.src === 'Exemplo' || excValida(s, x.id) || compStatus(c) !== 'sem') return; const fim = c.est || c.padrao; if (isoD(fim) > isoD(z.emIso)) m.push(`${compNome(c)} ficou sem suporte do fabricante em ${fmtIso(fim)}`); });
  return { st: m.length ? 'verificar' : 'aprovado', motivos: m, vence, dias: Math.round((vence - HOJE) / 864e5) };
}

/* ---- seloBloqueio ---- */
function seloBloqueio(s) {
  if (s.status === 'desativado') return 'Sistema descontinuado: não recebe selo.';
  if (naFila(s)) return 'A classificação ainda está na fila de classificação: conclua a classificação antes de aprovar.';
  if (s.reclass) return 'Há um pedido de reclassificação aguardando a Arquitetura: aprove depois da decisão.';
  if (abertas(s).length) return 'Resolva as divergências antes de aprovar.';
  return '';
}

/* ---- compStatus ---- */
function compStatus(c) {
  if (!c || !c.padrao) return 'desconhecida';
  const pd = isoD(c.padrao), dias = (pd - HOJE) / 864e5;
  if (dias > 365) return 'suportado';
  if (dias > 0) return 'proximo';
  if (c.est && isoD(c.est) > HOJE) return 'estendido';
  return 'sem';
}

/* ---- setRadar ---- */
function setRadar(id, v) {
  const c = compById(id); if (!c) return;
  c.radar = v; c.radarSrc = 'Arquitetura'; c.radarEm = agora();
  usoComp(id).forEach(s => logar(s, `Padrão de ${compNome(c)} definido pela Arquitetura: ${v ? RADAR[v].l : 'a definir'}`));
  toast(`${compNome(c)}: ${v ? RADAR[v].l : 'a definir'}`); renderCurrent();
}

/* ---- simular ---- */
function simular(id) {
  const down = new Map([[id, { nivel: 0, via: [], grau: 'para' }]]), fila = [[id, 0]];
  while (fila.length) {
    const [x, n] = fila.shift();
    EDGES.filter(e => e.from === x && (TIPO(e) === 'infra' || TIPO(e) === 'para')).forEach(e => {
      const g = TIPO(e) === 'infra' ? 'para' : (e.grau || 'para'), cur = down.get(e.to);
      if (!cur) { down.set(e.to, { nivel: n + 1, via: [e], grau: g }); if (g === 'para') fila.push([e.to, n + 1]); }
      else if (cur.nivel === n + 1) { cur.via.push(e); if (g === 'para' && cur.grau !== 'para') { cur.grau = 'para'; fila.push([e.to, n + 1]); } }
    });
  }
  const paraSet = new Set([...down].filter(([, v]) => v.grau === 'para').map(([k]) => k));
  const poss = new Map();
  paraSet.forEach(x => EDGES.filter(e => TIPO(e) === 'dados' && e.from === x && !down.has(e.to)).forEach(e => { if (!poss.has(e.to)) poss.set(e.to, []); poss.get(e.to).push(e); }));
  const funcs = new Map();
  Object.values(FUNC_INFO).forEach(f => {
    const sys = SYSTEMS.filter(s => s.caps.includes(f.id) && s.status !== 'desativado'), hit = sys.filter(s => down.has(s.id));
    if (hit.length) funcs.set(f.id, { estado: sys.every(s => paraSet.has(s.id)) ? 'para' : 'parcial', por: hit.map(s => s.id), total: sys.length });
  });
  [...down.keys()].forEach(x => (byId[x].impactFuncs || []).forEach(fx => {
    const est = fx.grau === 'degrada' ? 'degrada' : 'para', cur = funcs.get(fx.f);
    if (!cur) funcs.set(fx.f, { estado: est, por: [x], total: 0, decl: true });
    else { if (est === 'para') cur.estado = 'para'; cur.decl = true; if (!cur.por.includes(x)) cur.por.push(x); }
  }));
  return { id, down, paraSet, poss, funcs };
}

/* ---- visible ---- */
function visible() { return SYSTEMS.filter(passFilter); }

/* ---- naFila ---- */
s => s.tipo === 'sistema' && s.status !== 'desativado' && (!s.nat || !s.nat.r || !s.gestao)

/* ---- decideReclass ---- */
function decideReclass(id, ok) {
  const s = byId[id], p = s.reclass; if (!p) return;
  if (ok) {
    logar(s, `Reclassificação aprovada pela Arquitetura: ${natLabel(s.nat)} → ${natLabel(p.nat)} · ${PROF_LABEL[s.profundidade]} → ${PROF_LABEL[p.prof]}`);
    if (s.triagem) (s.triHist = s.triHist || []).unshift(s.triagem);
    s.nat = p.nat; s.gestao = p.gestao; s.f.gestaoConf = true; s.profundidade = p.prof; s.abr = p.abr; s.triagem = Object.assign({}, s.triagem || {}, { resp: p.tri, prof: p.prof }); aplicaDerivados(s);
    { const Ld = layerDe(p.nat, p.nat.ans); if (Ld) s.layer = Ld; }
    s.triagem = { resp: p.tri, prof: p.prof, por: p.por, quando: p.quando, origem: p.tri.map(() => ({ tipo: 'declarada' })) };
    s.classif = { origem: 'reclassificada', por: 'Arquitetura', quando: agora() };
    seloQuebra(s, 'Classificação alterada (reclassificação aprovada pela Arquitetura)');
  } else logar(s, `Reclassificação recusada pela Arquitetura (pedido de ${p.por})${Object.values(s.resolvidas || {}).some(r => r.reclass) ? ' — a divergência que gerou o pedido volta a ficar aberta' : ''}`);
  Object.keys(s.resolvidas || {}).forEach(k => { if (s.resolvidas[k].reclass) delete s.resolvidas[k]; });
  s.reclass = null; toast(ok ? 'Reclassificação aprovada' : 'Pedido recusado'); refreshAfterForm(s);
}

/* ---- regOk ---- */
function regOk(step) {
  const r = state.reg, a = r.a;
  if (step === 'ident') return !(r.nome.trim().length >= 2 && r.desc.trim().length >= 5 && r.por.trim()) ? 'Preencha nome, o que ele faz e quem está registrando.' : SYSTEMS.some(x => normNome(x.nome) === normNome(r.nome)) ? 'Já existe um ativo com este nome. Abra a ficha existente ou diferencie o nome (ex.: unidade ou ambiente).' : tecHits(r.nome.trim().toLowerCase()).length && !r.instancia ? 'O nome parece uma tecnologia: cadastre no Catálogo de tecnologias ou confirme que é uma instância própria.' : '';
  if (step === 'natureza') { const n = regNat(a); return n.r || n.confirmar ? '' : n.falta; }
  if (step === 'gestao') return r.gestao ? '' : 'Escolha o modelo de gestão.';
  if (step === 'extra') { const n = regNat(a), pode = !n.r || ['desenvolvida', 'produto_mercado', 'dados', 'extensao'].includes(n.r); return pode && PROD_Q.some(([k]) => !r.prod[k]) ? 'Responda as três perguntas de produto digital.' : ''; }
  if (step === 'prof') return [0, 1, 2, 3].every(i => r.tri[i] !== undefined) ? '' : 'Responda as quatro perguntas.';
  if (step === 'resumo') return r.mode === 'reclass' && r.just.trim().length < 10 ? 'Explique o motivo do pedido (mín. 10 caracteres).' : !r.por.trim() ? 'Informe seu nome.' : '';
  return '';
}

/* ---- tecHits ---- */
function tecHits(q) {
  if (q.length < 3) return [];
  if (SYSTEMS.some(x => x.nome.toLowerCase() === q)) return [];
  if (ATIVO_PALAVRAS.test(q)) return []; /* “Robô de cobrança em Python 3” é ativo, não tecnologia */
  const curto = q.split(/\s+/).length <= 4;
  const cat = COMPS.filter(c => { const p = c.prod.toLowerCase(), n = compNome(c).toLowerCase(); return (curto && q.includes(p)) || p.includes(q) || n.includes(q); }).map(c => compNome(c));
  const gen = TEC_GENERICAS.filter(g => q === g || q.startsWith(g + ' ') || (curto && q.includes(g) && /\d/.test(q)));
  return cat.length ? cat.slice(0, 4) : gen.length ? [gen[0]] : [];
}

/* ---- normNome ---- */
x => (x || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()

/* ---- platRiscos ---- */
function platRiscos(s) {
  const a = s.answers || {}, r = [];
  if (s.nat && s.nat.r === 'extensao') { if (/^Não|^Às vezes/.test(a.e2 || '')) r.push('não é testada a cada atualização'); if (a.e1 === 'Ninguém definido') r.push('ninguém corrige se a atualização quebrar'); }
  if (s.nat && s.nat.r === 'modulo' && a.m2 === 'Licenciado, sem uso') r.push('licenciado e sem uso');
  if (!s.resp) r.push('sem responsável técnico');
  return r;
}

/* ---- resumoImpacto ---- */
function resumoImpacto(s) { const a = (s.answers || {}).d3; return a && a !== 'Não sei' && a !== 'Ver ficha' ? a : ''; }

/* ---- completude ---- */
function completude(s) {
  if (s.tipo !== 'sistema') return 1;
  const F = fieldsOf(s), f = F.reduce((a, x) => { const st = x.st(s); return a + (st === 'ok' ? 1 : st === 'proposta' ? 0.5 : 0); }, 0);
  const r = allReq(s);
  return (f + r.filter(q => isAns(s, q.id)).length) / (F.length + r.length);
}

/* ---- pct ---- */
(a, b) => b ? Math.round(a / b * 100) : 0

/* ---- natFrom ---- */
function natFrom(a) {
  a = a || {};
  if (a.q1 === 'dentro') return a.pai ? { r: 'modulo', pai: a.pai } : { r: '', falta: 'Escolha a plataforma-pai.' };
  if (a.q1 !== 'sozinho') return { r: '', falta: 'Responda a primeira pergunta da natureza.' };
  const nxt = NAT_Q.find(q => q.show(a) && !a[q.id]); if (nxt) return { r: '', falta: `Falta responder: ${nxt.q}` };
  const r = a.q2 === 'tec' ? 'componente' : a.q2 === 'to' ? 'automacao_to' : a.q2 === 'dados' ? 'dados' : a.q2 === 'auto' ? 'automacao' : a.q3 === 'mercado' ? (a.q4 === 'amplo' ? 'plataforma' : 'app_mercado') : 'desenvolvida';
  return { r, sub: a.q3 || '', produto: a.q5 === 'sim' };
}

/* ---- optQs ---- */
function optQs(s, step, prof = s.profundidade) { return prof === 'basica' && step.id === 'dep' ? step.qs.filter(q => OPT_BAS.includes(q.id) && !naQ(s, q)) : []; }

/* ---- openReg ---- */
function openReg(mode, id) {
  regFocus = document.activeElement;
  const s = id && byId[id];
  state.reg = { mode, id: id || '', i: 0, a: {}, tri: {}, prod: {}, areas: [], gestao: s ? s.gestao || '' : '', nome: '', desc: '', por: state.formPor || '', just: '' };
  if (s) {
    const n = s.nat || {};
    if (n.ans && n.ans.campo) state.reg.a = Object.assign({}, n.ans); /* reaproveita as respostas dadas no registro */
    else if (n.r === 'automacao_to') state.reg.a = { campo: 'sinais' };
    else if (n.r === 'modulo' || n.r === 'extensao') state.reg.a = { campo: 'nao', dentro: 'sim', pai: n.pai, quemDentro: n.r === 'modulo' ? 'mesmo' : n.sub === 'aegea' ? 'aegea' : 'outro' };
    else if (n.r) state.reg.a = { campo: 'nao', dentro: 'nao', uso: n.r === 'componente' ? ({ integ: 'b', infra: 'g' }[s.layer] || 'c') : ({ dados: 'd', automacao: 'a' }[n.r] || (s.layer === 'front' ? 'f' : 'e')), quem: { desenvolvida: 'ti', automacao: 'ti', produto_mercado: 'fornecedor' }[n.r] || '' };
    if (s.triagem) s.triagem.resp.forEach((x, i) => { state.reg.tri[i] = x === 'ns' ? 'ns' : x; });
    if (n.prodAns) state.reg.prod = Object.assign({}, n.prodAns);
    else if (n.produto) PROD_Q.forEach(([k]) => { state.reg.prod[k] = 'sim'; });
    state.reg.areas = s.abr ? [...s.abr] : (s.area ? [s.area] : []);
  }
  document.getElementById('reg-modal').classList.remove('hidden');
  regRender();
  document.getElementById('reg-title')?.focus();
}

