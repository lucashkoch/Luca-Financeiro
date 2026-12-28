const $ = (s, root=document) => root.querySelector(s);
const $$ = (s, root=document) => [...root.querySelectorAll(s)];
const money = v => new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL'}).format(Number(v||0));
const fmtDate = v => { if(!v) return '—'; const d=new Date(v.length===10?v+'T12:00:00':v); return Number.isNaN(d.getTime())?'—':d.toLocaleDateString('pt-BR'); };
const monthNow = () => { const d=new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`; };
const todayISO = () => { const d=new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; };
function isoDateToBR(value){if(!value)return '';const match=String(value).match(/^(\d{4})-(\d{2})-(\d{2})/);return match?`${match[3]}/${match[2]}/${match[1]}`:String(value);}
function formatDateDigits(value){const digits=String(value||'').replace(/\D/g,'').slice(0,8);if(digits.length<=2)return digits;if(digits.length<=4)return `${digits.slice(0,2)}/${digits.slice(2)}`;return `${digits.slice(0,2)}/${digits.slice(2,4)}/${digits.slice(4)}`;}
function dateInputToISO(value, required=false){
  let raw=String(value||'').trim();if(!raw){if(required)throw new Error('Informe a data no formato dd/mm/aaaa.');return null;}if(/^\d{8}$/.test(raw))raw=formatDateDigits(raw);
  const match=raw.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);if(!match)throw new Error(`Confira a data “${raw}”. Use o formato dd/mm/aaaa.`);
  const day=Number(match[1]),month=Number(match[2]),year=Number(match[3]);const check=new Date(year,month-1,day);
  if(check.getFullYear()!==year||check.getMonth()!==month-1||check.getDate()!==day)throw new Error(`A data “${raw}” não existe. Confira o dia, mês e ano.`);
  return `${String(year).padStart(4,'0')}-${String(month).padStart(2,'0')}-${String(day).padStart(2,'0')}`;
}
function setTodayOnDateFields(form){form.querySelectorAll('[data-default-today]').forEach(el=>{if(!el.value)el.value=isoDateToBR(todayISO());});}
function setupBrazilianDateInputs(){
  $$('.date-br').forEach(el=>{
    if(el.dataset.dateMaskReady)return;el.dataset.dateMaskReady='1';
    el.addEventListener('focus',()=>el.setCustomValidity(''));
    el.form?.addEventListener('reset',()=>el.setCustomValidity(''));
    el.addEventListener('input',()=>{
      const before=el.value.slice(0,el.selectionStart??el.value.length).replace(/\D/g,'').length;el.value=formatDateDigits(el.value);let pos=0,count=0;
      while(pos<el.value.length&&count<before){if(/\d/.test(el.value[pos]))count++;pos++;}
      el.setSelectionRange(pos,pos);el.setCustomValidity('');
    });
    el.addEventListener('blur',()=>{if(!el.value){el.setCustomValidity('');return;}try{dateInputToISO(el.value);el.setCustomValidity('');}catch{el.setCustomValidity('Use uma data válida no formato dd/mm/aaaa.');}});
  });
}


// ---- 1.9.0: Brazilian formatting helpers and pt-BR controls -------------------------------
const MONTHS_PT=['janeiro','fevereiro','março','abril','maio','junho','julho','agosto','setembro','outubro','novembro','dezembro'];
const MONTHS_SHORT=['jan','fev','mar','abr','mai','jun','jul','ago','set','out','nov','dez'];
function plural(n,one,many){return `${n} ${Number(n)===1?one:many}`;}
function monthLabel(period){const m=String(period||'').match(/^(\d{4})-(\d{2})/);return m?`${MONTHS_PT[Number(m[2])-1]} de ${m[1]}`:'—';}
function shiftMonth(period,delta){const m=String(period||monthNow()).match(/^(\d{4})-(\d{2})/);const d=new Date(Number(m[1]),Number(m[2])-1+delta,1);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`;}
// Accepts "1.234,56", "1234,56", "1234.56", "R$ 12" and returns "1234.56" ('' when invalid).
function parseMoneyBR(value){
  let s=String(value??'').replace(/R\$|\s|\u00a0/g,'').trim();if(!s)return '';
  const negative=/^[-−–]/.test(s);s=s.replace(/^[-−–+]/,'');
  if(s.includes(','))s=s.replace(/\./g,'').replace(',','.');
  else if(/^\d{1,3}(\.\d{3})+$/.test(s))s=s.replace(/\./g,'');
  if(!/^\d+(\.\d+)?$/.test(s))return '';
  return (negative?'-':'')+Number(s).toFixed(2);
}
function formatMoneyInput(value){const v=parseMoneyBR(value);if(v==='')return String(value??'');return new Intl.NumberFormat('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2}).format(Number(v));}
const nativeValue=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');
function setupMoneyInputs(root=document){
  $$('input.money-input',root).forEach(el=>{
    if(el.dataset.moneyReady)return;el.dataset.moneyReady='1';
    // Code reads .value as "1234.56"; the person sees and types "1.234,56".
    Object.defineProperty(el,'value',{configurable:true,get(){const raw=nativeValue.get.call(this);const v=parseMoneyBR(raw);return v===''?raw:v;},set(v){nativeValue.set.call(this,v===''||v==null?'':formatMoneyInput(v));}});
    el.addEventListener('blur',()=>{const raw=nativeValue.get.call(el);if(raw&&parseMoneyBR(raw)!=='')nativeValue.set.call(el,formatMoneyInput(raw));el.setCustomValidity(raw&&parseMoneyBR(raw)===''?'Use um valor como 1.234,56.':'');});
    el.addEventListener('input',()=>el.setCustomValidity(''));
    const initial=el.getAttribute('value');if(initial)nativeValue.set.call(el,formatMoneyInput(initial));
  });
}
function setupMonthPickers(root=document){
  $$('input[data-month-picker]',root).forEach(input=>{
    if(input.dataset.pickerReady)return;input.dataset.pickerReady='1';
    const wrap=document.createElement('div');wrap.className='month-picker';
    wrap.innerHTML=`<button type="button" class="mp-step" data-step="-1" aria-label="Mês anterior" title="Mês anterior">‹</button><button type="button" class="mp-label" aria-haspopup="true"></button><button type="button" class="mp-step" data-step="1" aria-label="Próximo mês" title="Próximo mês">›</button><div class="mp-pop hidden" role="dialog" aria-label="Escolher mês"><div class="mp-year"><button type="button" data-year="-1" aria-label="Ano anterior">‹</button><strong></strong><button type="button" data-year="1" aria-label="Próximo ano">›</button></div><div class="mp-grid">${MONTHS_SHORT.map((m,i)=>`<button type="button" data-month="${i+1}">${m}</button>`).join('')}</div></div>`;
    input.after(wrap);
    const label=$('.mp-label',wrap),pop=$('.mp-pop',wrap);let popYear=null;
    const render=()=>{const v=nativeValue.get.call(input)||monthNow();label.textContent=monthLabel(v);label.title=`Escolher mês (${monthLabel(v)})`;};
    const renderPop=()=>{const v=nativeValue.get.call(input)||monthNow();$('.mp-year strong',pop).textContent=popYear;$$('[data-month]',pop).forEach(b=>b.classList.toggle('active',`${popYear}-${String(b.dataset.month).padStart(2,'0')}`===v));};
    const commit=v=>{nativeValue.set.call(input,v);render();input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));};
    Object.defineProperty(input,'value',{configurable:true,get(){return nativeValue.get.call(this);},set(v){nativeValue.set.call(this,v);render();}});
    wrap.addEventListener('click',e=>{
      const step=e.target.closest('.mp-step');if(step){commit(shiftMonth(nativeValue.get.call(input)||monthNow(),Number(step.dataset.step)));return;}
      if(e.target.closest('.mp-label')){popYear=Number((nativeValue.get.call(input)||monthNow()).slice(0,4));renderPop();pop.classList.toggle('hidden');return;}
      const y=e.target.closest('[data-year]');if(y){popYear+=Number(y.dataset.year);renderPop();return;}
      const m=e.target.closest('[data-month]');if(m){pop.classList.add('hidden');commit(`${popYear}-${String(m.dataset.month).padStart(2,'0')}`);}
    });
    document.addEventListener('click',e=>{if(!wrap.contains(e.target))pop.classList.add('hidden');});
    wrap.addEventListener('keydown',e=>{if(e.key==='Escape'){pop.classList.add('hidden');e.stopPropagation();}});
    if(!nativeValue.get.call(input))nativeValue.set.call(input,monthNow());
    const syncHidden=()=>wrap.classList.toggle('hidden',input.classList.contains('hidden'));
    new MutationObserver(syncHidden).observe(input,{attributes:true,attributeFilter:['class']});syncHidden();
    render();
  });
}
function setupFilePickers(root=document){
  $$('input[type="file"]',root).forEach(input=>{
    if(input.dataset.fileReady)return;input.dataset.fileReady='1';
    const wrap=document.createElement('label');wrap.className='file-picker';
    input.before(wrap);wrap.appendChild(input);
    wrap.insertAdjacentHTML('beforeend','<span class="btn btn-light file-picker-button">Escolher arquivo</span><span class="file-picker-name">Nenhum arquivo escolhido</span>');
    const name=$('.file-picker-name',wrap);
    const update=()=>{name.textContent=input.files&&input.files.length?input.files[0].name:'Nenhum arquivo escolhido';wrap.classList.toggle('has-file',!!(input.files&&input.files.length));};
    input.addEventListener('change',update);input.form?.addEventListener('reset',()=>setTimeout(update,0));
    new MutationObserver(update).observe(input,{attributes:true});
  });
}
// Phone layout: each table row becomes a card, so every cell needs its column name.
function labelTableCells(table){
  const heads=$$('thead th',table).map(th=>th.textContent.trim());if(!heads.length)return;
  $$('tbody tr',table).forEach(tr=>[...tr.children].forEach((td,i)=>{if(td.tagName==='TD'&&!td.hasAttribute('colspan')&&heads[i]&&!td.dataset.label)td.dataset.label=heads[i].charAt(0)+heads[i].slice(1).toLowerCase();}));
}
function setupResponsiveTables(){
  $$('.table-wrap table').forEach(labelTableCells);
  const observer=new MutationObserver(records=>{const tables=new Set();records.forEach(r=>{const table=r.target.closest?.('table');if(table)tables.add(table);});tables.forEach(labelTableCells);});
  $$('.table-wrap tbody').forEach(tb=>observer.observe(tb,{childList:true}));
}

const accountTypes = {checking:'Conta corrente',savings:'Poupança',wallet:'Carteira / dinheiro',investment:'Investimento',credit_card:'Cartão de crédito',other:'Outro'};
const paymentLabels = {debit:'Débito',credit:'Crédito',pix:'Pix',cash:'Dinheiro',boleto:'Boleto',transfer:'Transferência',other:'Não informado'};
const fallbackCategories=['Alimentação','Mercado','Transporte','Moradia','Saúde','Cuidados pessoais','Lazer','Esportes','Assinaturas','Educação','Compras','Pets','Viagem','Salário','Freelance','Investimentos','Outros'];
let categories=[], accounts=[], allAccountsCache=[], paymentMethods=[], selectedPage='dashboard', pendingAssistant=null, mediaRecorder=null, recordedChunks=[], currentUser=null;
let defaultAccountId=null, defaultPaymentMethodId=null;
let transactionPage=1, transactionPageSize=50, transactionTotal=0;

function applyTheme(theme, persist=true){
  const next=theme==='light'?'light':'dark';
  document.documentElement.dataset.theme=next;
  if(persist){try{localStorage.setItem('luca-theme',next);}catch{}}
  const button=$('#theme-toggle');
  if(button){
    const isDark=next==='dark';
    button.innerHTML=`<span class="theme-toggle-icon" aria-hidden="true">${isDark?'☀':'☾'}</span><span class="theme-toggle-label">Tema ${isDark?'claro':'escuro'}</span>`;
    button.setAttribute('aria-label',`Ativar tema ${isDark?'claro':'escuro'}`);
    button.title=`Ativar tema ${isDark?'claro':'escuro'}`;
    button.setAttribute('aria-pressed',String(isDark));
  }
  const themeColor=document.querySelector('meta[name="theme-color"]');
  if(themeColor)themeColor.content=next==='dark'?'#0b1020':'#f5f6fa';
}
function initTheme(){
  const saved=(()=>{try{return localStorage.getItem('luca-theme');}catch{return null;}})();
  applyTheme(saved==='light'?'light':'dark',false);
  $('#theme-toggle')?.addEventListener('click',()=>{
    const next=document.documentElement.dataset.theme==='dark'?'light':'dark';
    applyTheme(next,true);
    if(selectedPage==='dashboard')renderDashboard().catch(err=>showNotice(err.message,'error'));
    if(selectedPage==='reports')renderReports().catch(err=>showNotice(err.message,'error'));
  });
}
function cssVar(name,fallback=''){return getComputedStyle(document.documentElement).getPropertyValue(name).trim()||fallback;}
const fontStacks={
  'Inter':'Inter, \"Segoe UI\", Arial, sans-serif',
  'Manrope':'Manrope, Inter, \"Segoe UI\", sans-serif',
  'Space Grotesk':'\"Space Grotesk\", Inter, \"Segoe UI\", sans-serif',
  'System':'system-ui, \"Segoe UI\", Arial, sans-serif'
};
function applyAppearance(prefs={}){
  const root=document.documentElement;
  const font=fontStacks[prefs.font_family]||fontStacks.Inter;
  const scale=['0.9','1.0','1.1','1.2'].includes(String(prefs.font_scale))?String(prefs.font_scale):'1.0';
  const density=prefs.density==='compact'?'compact':'comfortable';
  root.style.setProperty('--font-ui',font);
  root.style.setProperty('--ui-scale',scale);
  root.dataset.density=density;
  root.dataset.fontFamily=prefs.font_family||'Inter';
  root.dataset.fontScale=scale;
  root.dataset.density=density;
  if($('#appearance-font'))$('#appearance-font').value=prefs.font_family||'Inter';
  if($('#appearance-scale'))$('#appearance-scale').value=scale;
  if($('#appearance-density'))$('#appearance-density').value=density;
  updateAppearancePreview();
}
function updateAppearancePreview(){
  const preview=$('#appearance-preview');if(!preview)return;
  const font=$('#appearance-font')?.value||'Inter';
  const scale=$('#appearance-scale')?.value||'1.0';
  preview.style.fontFamily=fontStacks[font]||fontStacks.Inter;
  preview.style.setProperty('--preview-scale',scale);
  preview.style.transform='scale(1)';
  preview.dataset.font=font;
}

async function api(url, options={}){
  const res=await fetch(url,options);
  if(!res.ok){let message=`Erro ${res.status}`;try{const j=await res.json();message=j.detail||j.message||message;if(Array.isArray(message))message=message.map(d=>d?.msg||String(d)).join(' ');}catch{}if(res.status===401&&!location.pathname.startsWith('/auth'))location.replace('/');throw new Error(message);}
  const type=res.headers.get('content-type')||'';
  return type.includes('application/json')?res.json():res;
}
function showNotice(message, type='success'){
  const el=$('#notice');el.textContent=message;el.className=`notice ${type==='error'?'error':''}`;
  window.scrollTo({top:0,behavior:'smooth'});setTimeout(()=>el.classList.add('hidden'),5000);
}
function formObject(form){const data=Object.fromEntries(new FormData(form).entries());$$('input.money-input',form).forEach(el=>{if(el.name&&el.name in data)data[el.name]=el.value;});return data;}
function fillSelect(select, items, placeholder='Selecione...'){
  if(!select)return;const old=select.value;
  select.innerHTML=`<option value="">${placeholder}</option>`+items.map(a=>`<option value="${a.id}">${escapeHtml(a.name)}</option>`).join('');
  if(items.some(a=>String(a.id)===old))select.value=old;
}
function escapeHtml(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function iconFor(type){return ({checking:'▤',savings:'◈',wallet:'◉',investment:'↗',credit_card:'▣',other:'▧'})[type]||'▤';}
function colorAmount(kind,value){return `<span class="${kind==='income'?'amount-pos':'amount-neg'}">${kind==='income'?'+':'−'} ${money(value)}</span>`;}

function fillAccountDefaultMethod(item){
  const select=$('#account-default-method');if(!select)return;
  const general=paymentMethods.find(m=>String(m.id)===String(defaultPaymentMethodId))||paymentMethods.find(m=>m.is_default);
  const card=item?.account_type==='credit_card';
  select.innerHTML=`<option value="">Usar o padrão geral${general?` (${escapeHtml(general.name)})`:''}</option>`+paymentMethods.filter(m=>m.active&&(!card||m.code==='credit')).map(m=>`<option value="${m.id}">${escapeHtml(m.name)}</option>`).join('');
  select.value=item?.default_payment_method_id&&[...select.options].some(o=>o.value===String(item.default_payment_method_id))?String(item.default_payment_method_id):'';
}
// Payment method suggested for an account: its own default, else the profile default.
function methodForAccount(accountId){
  const account=accounts.find(a=>String(a.id)===String(accountId))||allAccountsCache.find(a=>String(a.id)===String(accountId));
  const own=account?.default_payment_method_id;
  if(own&&paymentMethods.some(m=>m.id===own&&m.active))return own;
  return defaultPaymentMethodId||paymentMethods.find(m=>m.is_default&&m.active)?.id||paymentMethodIdForCode('debit');
}
function setAccountFormMode(item){
  const f=$('#account-form'),editing=!!item,card=item?.account_type==='credit_card';
  f.reset();f.editing_id.value=editing?String(item.id):'';
  $('#account-modal-title').textContent=editing?'Editar conta':'Nova conta';
  $('#account-modal-subtitle').textContent=editing?`${item.name} · o histórico de lançamentos é mantido.`:'Cadastre uma conta financeira.';
  $('#account-submit').textContent=editing?'Salvar alterações':'Salvar conta';
  const type=$('#account-type');type.value=editing?item.account_type:'checking';type.disabled=card;$('#account-type-hint').classList.toggle('hidden',!card);
  $('#account-balance-label').textContent=card?'Dívida inicial do cartão (R$)':'Saldo inicial da conta (R$)';
  $('#account-balance-hint').textContent=card?'Dívida que o cartão já tinha antes de você usar o Luca.':'Quanto havia na conta quando você começou a usar o Luca. O saldo atual soma os lançamentos a partir dele.';
  fillAccountDefaultMethod(item);$('#account-is-default').disabled=card;$('#account-is-default').dataset.original=editing&&item.is_default?'1':'0';
  $('#account-type-hint').textContent=card?'O tipo de um cartão antigo não pode ser alterado.':'';
  if(editing){f.name.value=item.name;f.initial_balance.value=item.initial_balance;f.credit_limit.value=Number(item.credit_limit||0)>0?item.credit_limit:'';f.closing_day.value=item.closing_day||'';f.due_day.value=item.due_day||'';$('#account-is-default').checked=!!item.is_default;}
}
function navigate(page){
  selectedPage=page;$$('.page').forEach(el=>el.classList.toggle('active',el.id===`page-${page}`));
  $$('.nav-item').forEach(el=>el.classList.toggle('active',el.dataset.page===page));
  const titles={dashboard:['SEU DINHEIRO, SOB SEU CONTROLE','Visão geral'],transactions:['MOVIMENTAÇÕES','Lançamentos'],accounts:['SEU PATRIMÔNIO','Minhas contas'],investments:['PLANEJAMENTO FINANCEIRO','Economias & investimentos'],budgets:['PLANEJAMENTO','Limites mensais'],goals:['OBJETIVOS FINANCEIROS','Metas de economia'],recurring:['AUTOMAÇÃO COM CONTROLE','Recorrências'],categories:['ORGANIZAÇÃO','Categorias'],friends:['ACERTOS E COMPROMISSOS','Devendo / A receber'],assistant:['ASSISTENTE PESSOAL','Falar com Luca'],reports:['ANÁLISE FINANCEIRA','Relatórios'],settings:['PREFERÊNCIAS','Configurações']};
  $('#page-eyebrow').textContent=titles[page][0];$('#page-title').textContent=titles[page][1];
  if(page==='dashboard')renderDashboard();if(page==='transactions')renderTransactions();if(page==='accounts')renderAccounts();if(page==='investments')renderInvestments();if(page==='budgets')renderBudgets();if(page==='goals')renderGoals();if(page==='recurring')renderRecurring();if(page==='categories')renderCategories();if(page==='friends')renderFriends();if(page==='reports')renderReports();if(page==='settings')renderSettings();
}
function openModal(id){const el=document.getElementById(id);if(!el)return;el.classList.remove('hidden');if(id==='transaction-modal')updateCreditIncomeHelp();}
function closeModal(el){if(!el||typeof el.closest!=='function')return;el.closest('.modal-backdrop')?.classList.add('hidden');}

async function loadAccounts(){
  accounts=await api('/accounts');const usable=accounts.filter(a=>a.account_type!=='credit_card');
  fillSelect($('#tx-account'),usable,'Todas as contas');fillSelect($('#tx-form-account'),usable,'Selecione uma conta');fillSelect($('#transfer-from'),usable,'Conta de origem');fillSelect($('#transfer-to'),usable,'Conta de destino');fillSelect($('#recurring-account'),usable,'Selecione uma conta');fillSelect($('#credit-payment-account'),usable,'Selecione a conta da fatura');fillSelect($('#credit-payment-from'),usable,'Selecione a conta que pagou');fillSelect($('#default-account'),usable,'Nenhuma conta padrão');fillSelect($('#import-csv-account'),usable,'Selecione uma conta');fillSelect($('#friend-settlement-account'),usable,'Selecione uma conta');
  paymentMethods=await api('/payment-methods');
  const settings=await api('/settings');
  const accountFromList=usable.find(a=>a.is_default&&a.active);
  defaultAccountId=settings.default_account_id||accountFromList?.id||null;
  defaultPaymentMethodId=settings.default_payment_method_id||paymentMethods.find(m=>m.is_default&&m.active)?.id||paymentMethodIdForCode('debit');
  if($('#friend-settlement-account'))$('#friend-settlement-account').value=defaultAccountId?String(defaultAccountId):String(usable[0]?.id||'');
  fillFriendSettlementPaymentMethods();
  categories=await api('/categories');fillCategorySelect($('#tx-form-category'));fillCategorySelect($('#budget-category'));fillCategorySelect($('#recurring-category'));fillCategoryFilter();
  fillPaymentMethodSelect($('#tx-form-method'));fillPaymentMethodSelect($('#recurring-method'));fillPaymentMethodSelect($('#default-payment-method'));fillPaymentMethodFilter();
  applyNewEntryDefaults();
  if($('#default-account'))$('#default-account').value=defaultAccountId?String(defaultAccountId):'';
  if($('#default-payment-method'))$('#default-payment-method').value=defaultPaymentMethodId?String(defaultPaymentMethodId):'';
  applyAppearance(settings);
}
function ensureSelectOption(select,value,label){if(!select||value===null||value===undefined||value==='')return;if([...select.options].some(o=>o.value===String(value)))return;const option=document.createElement('option');option.value=String(value);option.textContent=label;option.dataset.temporary='1';select.append(option);}
function fillPaymentMethodSelect(select){if(!select)return;const old=select.value;select.innerHTML='<option value="">Selecione...</option>'+paymentMethods.filter(m=>m.active).map(m=>`<option value="${m.id}">${escapeHtml(m.name)}</option>`).join('');if(paymentMethods.some(m=>String(m.id)===old&&m.active))select.value=old;else if(defaultPaymentMethodId&&paymentMethods.some(m=>String(m.id)===String(defaultPaymentMethodId)&&m.active))select.value=String(defaultPaymentMethodId);else if(paymentMethods.length)select.value=String(paymentMethods.find(m=>m.code==='debit'&&m.active)?.id||paymentMethods.find(m=>m.active)?.id||'');}
function fillFriendSettlementPaymentMethods(){const select=$('#friend-settlement-method');if(!select)return;const eligible=paymentMethods.filter(m=>m.active&&m.code!=='credit');const preferred=eligible.find(m=>String(m.id)===String(defaultPaymentMethodId))||eligible.find(m=>m.code==='pix')||eligible.find(m=>m.code==='debit')||eligible[0];select.innerHTML='<option value="">Selecione uma forma</option>'+eligible.map(m=>`<option value="${m.id}">${escapeHtml(m.name)}</option>`).join('');select.value=preferred?String(preferred.id):'';}
function fillPaymentMethodFilter(){const select=$('#tx-payment-filter');if(!select)return;const old=select.value;select.innerHTML='<option value="">Todas as formas</option>'+paymentMethods.filter(m=>m.active).map(m=>`<option value="${m.id}">${escapeHtml(m.name)}</option>`).join('');if(paymentMethods.some(m=>String(m.id)===old&&m.active))select.value=old;}
function paymentMethodIdForCode(code){return paymentMethods.find(m=>m.code===code)?.id||paymentMethods.find(m=>m.name.toLowerCase()===String(code).toLowerCase())?.id||null;}
function fillCategorySelect(sel){if(!sel)return;const old=sel.value,names=categories.length?categories.map(c=>c.name):fallbackCategories;sel.innerHTML=names.map(name=>`<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join('');if(names.includes(old))sel.value=old;else if(names.includes('Outros'))sel.value='Outros';}
function fillCategoryFilter(){const sel=$('#tx-category-filter');if(!sel)return;const old=sel.value;const names=categories.length?categories.map(c=>c.name):fallbackCategories;sel.innerHTML='<option value="">Todas as categorias</option>'+names.map(name=>`<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join('');if(names.includes(old))sel.value=old;}
function applyNewEntryDefaults(){
  const preferredAccount=defaultAccountId||accounts.find(a=>a.is_default&&a.active&&a.account_type!=='credit_card')?.id||null;
  const preferredMethod=methodForAccount(preferredAccount);
  for(const selector of ['#tx-form-account','#recurring-account']){const select=$(selector);if(select&&preferredAccount&&[...select.options].some(o=>o.value===String(preferredAccount)))select.value=String(preferredAccount);}
  for(const selector of ['#tx-form-method','#recurring-method']){const select=$(selector);if(select&&preferredMethod&&[...select.options].some(o=>o.value===String(preferredMethod)))select.value=String(preferredMethod);}
}
function updateInstallmentAmountHelp(){
  const f=$('#transaction-form');if(!f)return;
  const total=Math.max(1,Number(f.installments_total.value||1));
  const mode=f.installment_amount_mode.value||'purchase_total';
  const isEditingGroup=f.dataset.editGroup==='true';
  const amount=Number(String(f.amount.value||'0').replace(',','.'))||0;
  const eligible=f.kind.value==='expense'&&Number(f.payment_method_id.value||0)===Number(paymentMethodIdForCode('credit')||-1);
  const panel=$('#tx-installment-panel');
  if(panel)panel.classList.toggle('hidden',!eligible&&!isEditingGroup);
  $('#tx-installment-mode-label')?.classList.toggle('hidden',total<=1||isEditingGroup);
  const label=$('#tx-amount-label');
  if(label&&label.firstChild)label.firstChild.textContent=total>1?(isEditingGroup||mode==='per_installment'?'Valor de cada parcela (R$)':'Valor total da compra (R$)'):'Valor (R$)';
  const help=$('#tx-installment-help');
  if(help){
    if(isEditingGroup){
      help.textContent='';
      $('#tx-edit-group-help')?.classList.remove('hidden');
    }else if(total<=1){
      help.textContent='';
    }else if(amount<=0){
      help.textContent=mode==='purchase_total'?'Informe o valor total da compra para calcular cada parcela.':'Informe o valor de cada parcela.';
    }else if(mode==='purchase_total'){
      const base=Math.floor(Math.round(amount*100)/total)/100;
      help.textContent=`O Luca dividirá ${money(amount)} em ${total} parcelas de aproximadamente ${money(base)}. Eventuais centavos serão ajustados automaticamente.`;
    }else{
      help.textContent=`Serão criadas ${total} parcelas de ${money(amount)}. Total da compra: ${money(amount*total)}.`;
    }
  }
  const opening=$('#tx-opening-balance');
  if(opening){const allowed=f.kind.value==='expense'&&Number(f.payment_method_id.value||0)===Number(paymentMethodIdForCode('credit')||-1)&&total===1;$('#tx-opening-balance-label').classList.toggle('muted-small',!allowed);opening.disabled=!allowed;if(!allowed)opening.checked=false;}
}
function clearTemporaryOptions(form){$$('option[data-temporary]',form).forEach(option=>option.parentNode.removeChild(option));}
function prepareNewTransactionForm(){const f=$('#transaction-form');if(!f)return;clearTemporaryOptions(f);f.reset();f.editing_id.value='';f.dataset.editGroup='false';$('#tx-edit-group-help').classList.add('hidden');$('#tx-duplicate-help')?.classList.add('hidden');$('#tx-form-date').value=isoDateToBR(todayISO());f.installments_total.value=1;f.installment_amount_mode.value='purchase_total';f.installments_total.readOnly=false;f.is_opening_balance.checked=false;$('#tx-advanced-details').open=false;applyNewEntryDefaults();$('#transaction-modal h2').textContent='Novo lançamento';updateInstallmentAmountHelp();}
async function openTransactionDuplicate(transactionId){
  const selected=await api(`/transactions/${transactionId}`);
  if(selected.is_opening_balance)throw new Error('Saldos iniciais de fatura não podem ser duplicados como compras.');
  const f=$('#transaction-form');
  f.reset();f.editing_id.value='';f.dataset.editGroup='false';
  $('#tx-edit-group-help').classList.add('hidden');
  f.kind.value=selected.kind;
  f.amount.value=selected.amount;
  f.description.value=String(selected.description||'').replace(/\s+\(\d+\/\d+\)$/,'');
  const categorySelect=f.elements.category;
  if(![...categorySelect.options].some(option=>option.value===selected.category)){categorySelect.add(new Option(selected.category,selected.category));}
  categorySelect.value=selected.category;
  f.account_id.value=accounts.some(account=>Number(account.id)===Number(selected.account_id))?String(selected.account_id):'';
  const methodId=selected.payment_method_id||paymentMethodIdForCode(selected.payment_method)||'';
  f.payment_method_id.value=paymentMethods.some(method=>Number(method.id)===Number(methodId))?String(methodId):'';
  f.installments_total.value=1;f.installments_total.readOnly=false;
  f.installment_amount_mode.value='purchase_total';
  f.is_opening_balance.checked=false;$('#tx-advanced-details').open=false;
  f.occurred_at.value=isoDateToBR(todayISO());
  f.notes.value=selected.notes||'';
  const fromInstallment=Boolean(selected.installment_group_id);
  const duplicateHelp=$('#tx-duplicate-help');
  duplicateHelp.textContent=fromInstallment
    ?'Você está copiando somente o valor desta parcela. O grupo original e as demais parcelas não serão duplicados. A data foi definida para hoje; revise antes de salvar.'
    :Number(selected.split_count||0)>0
      ?'A cópia não altera o original. A divisão por categorias não é copiada automaticamente; revise a categoria e a data antes de salvar.'
      :'A cópia não altera o lançamento original. A data foi definida para hoje; revise os dados antes de salvar.';
  $('#tx-duplicate-help').classList.remove('hidden');
  $('#transaction-modal h2').textContent='Duplicar lançamento';
  updateInstallmentAmountHelp();
  openModal('transaction-modal');
}
function prepareNewRecurringForm(){const f=$('#recurring-form');if(!f)return;f.reset();f.editing_id.value='';$('#recurring-modal h2').textContent='Nova recorrência';$('#recurring-date').value=isoDateToBR(todayISO());applyNewEntryDefaults();}
async function openRecurringEdit(ruleId){
  const rows=await api('/recurring?include_inactive=true');const item=rows.find(row=>Number(row.id)===Number(ruleId));if(!item)return;
  const f=$('#recurring-form');f.reset();f.editing_id.value=String(item.id);
  f.kind.value=item.kind;f.amount.value=item.amount;f.description.value=item.description;
  if(![...f.category.options].some(option=>option.value===item.category)){f.category.add(new Option(item.category,item.category));}
  f.category.value=item.category;f.account_id.value=String(item.account_id);
  f.payment_method_id.value=String(item.payment_method_id||'');f.frequency.value=item.frequency;
  f.next_due_date.value=isoDateToBR(item.next_due_date);
  $('#recurring-modal h2').textContent='Editar recorrência';openModal('recurring-modal');
}

async function renderDashboard(){
  const period=$('#dash-month').value||monthNow();const [summary,report,tx]=await Promise.all([api('/summary'),api(`/reports/monthly?year=${period.slice(0,4)}&month=${Number(period.slice(5,7))}&realized_until=${todayISO()}`),api(`/transactions?limit=6&end_date=${todayISO()}`)]);
  $('#stat-assets').textContent=money(summary.assets_total);$('#stat-debt').textContent=money(summary.credit_card_debt_total);$('#stat-friend-receivable').textContent=money(summary.friend_receivable_total);$('#stat-friend-payable').textContent=money(summary.friend_payable_total);$('#stat-net').textContent=money(summary.net_worth);$('#stat-result').textContent=money(report.monthly_result);$('#stat-result').style.color=Number(report.monthly_result)<0?cssVar('--negative','#dc7777'):cssVar('--ink','#182238');$('#stat-month-detail').textContent=`${money(report.income_total)} em receitas · ${money(report.expense_total)} em despesas · realizado até ${fmtDate(todayISO())}`;
  const visibleDashboardAccounts=summary.accounts.filter(a=>a.account_type!=='credit_card');$('#dashboard-accounts').innerHTML=visibleDashboardAccounts.length?visibleDashboardAccounts.slice(0,5).map(a=>`<div class="mini-account"><div class="mini-icon">${iconFor(a.account_type)}</div><div class="meta"><strong>${escapeHtml(a.name)}</strong><small>${accountTypes[a.account_type]}</small></div><b>${a.account_type==='credit_card'?'− ':''}${money(a.balance)}</b></div>`).join(''):'<div class="empty-state">Cadastre sua primeira conta.</div>';
  const cats=report.expenses_by_category.slice(0,5);const max=Math.max(1,...cats.map(c=>Number(c.amount)));
  $('#category-breakdown').innerHTML=cats.length?cats.map(c=>`<div class="category-row"><span>${escapeHtml(c.category)}</span><strong>${money(c.amount)}</strong><div class="progress"><i style="width:${Number(c.amount)/max*100}%"></i></div></div>`).join(''):'<div class="empty-state">Sem despesas neste mês.</div>';
  $('#recent-transactions').innerHTML=tx.length?tx.map(t=>`<div class="recent-item"><div class="recent-icon">${t.kind==='income'?'↗':'↘'}</div><div class="meta"><strong>${escapeHtml(t.description)}</strong><small>${escapeHtml(t.category)} · ${escapeHtml(t.account_name||'')}</small></div><b class="${t.kind==='income'?'amount-income':'amount-expense'}">${t.kind==='income'?'+':'−'}${money(t.amount)}</b></div>`).join(''):'<div class="empty-state">Seus lançamentos aparecerão aqui.</div>';
  if(period!==monthNow())$('#stat-month-detail').textContent=`${money(report.income_total)} em receitas · ${money(report.expense_total)} em despesas · mês ${period.slice(5,7)}/${period.slice(0,4)}`;
  drawDailyChart($('#daily-chart'),report.daily||[]);
  try{await renderInsights();}catch(err){console.error('Agenda indisponível',err);}
  await renderFriendReminderBanner('#dashboard-friend-reminders');
  await notifyFriendReminders();
}
let agendaExpanded=false,lastInsights=null;
async function renderInsights(){
  const data=await api('/insights/overview?days=30');lastInsights=data;
  const alerts=$('#dashboard-alerts');
  alerts.innerHTML=data.alerts.map(a=>`<button type="button" class="attention-item ${a.level==='danger'?'danger':''}" data-go="${escapeHtml(a.go||'dashboard')}"><strong>${a.level==='danger'?'⛔':'⚠️'} ${escapeHtml(a.title)}</strong><span>${escapeHtml(a.detail)}</span></button>`).join('');
  alerts.classList.toggle('hidden',!data.alerts.length);
  const p=data.projection,projected=Number(p.projected_balance);
  $('#projection-row').innerHTML=`<span class="projection-label">Saldo previsto em ${fmtDate(p.month_end)}</span><span class="projection-value ${projected<0?'negative':''}">${money(p.projected_balance)}</span><small>Estimativa: saldo de hoje ${money(p.current_balance)} + entradas ${money(p.expected_in)} − saídas ${money(p.expected_out)} previstas até o fim do mês (recorrências, lançamentos agendados e faturas). Acertos com pessoas aparecem na lista, mas ficam fora da conta.</small>`;
  renderAgendaList();
}
function renderAgendaList(){
  const items=lastInsights?.upcoming||[],visible=agendaExpanded?items:items.slice(0,8);
  $('#agenda-list').innerHTML=visible.length?visible.map(i=>{const d=new Date(i.date+'T12:00:00');return `<div class="agenda-item"><div class="agenda-date">${String(d.getDate()).padStart(2,'0')}/${String(d.getMonth()+1).padStart(2,'0')}<small>${d.toLocaleDateString('pt-BR',{weekday:'short'}).replace('.','')}</small></div><div class="agenda-meta"><strong>${escapeHtml(i.description)}</strong><small>${escapeHtml(i.label)}${i.account?' · '+escapeHtml(i.account):''}</small></div><span class="agenda-amount ${i.direction==='in'?'in':'out'}">${i.direction==='in'?'+':'−'} ${money(i.amount)}</span></div>`;}).join(''):'<div class="empty-state">Nada previsto para os próximos 30 dias. Recorrências, lançamentos com data futura, faturas e acertos com vencimento aparecem aqui.</div>';
  const toggle=$('#agenda-toggle');toggle.classList.toggle('hidden',items.length<=8);toggle.textContent=agendaExpanded?'Mostrar menos':`Ver todos (${items.length})`;
}
function updateCreditIncomeHelp(){const help=$('#tx-credit-income-help');if(!help)return;const method=paymentMethods.find(m=>String(m.id)===String($('#tx-form-method').value));help.classList.toggle('hidden',!($('#tx-form-kind').value==='income'&&method?.code==='credit'));}
function drawDailyChart(canvas,data){if(!canvas)return;const ctx=canvas.getContext('2d'),w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio||1;canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.clearRect(0,0,w,h);const pad={l:34,r:10,t:10,b:25},cw=w-pad.l-pad.r,ch=h-pad.t-pad.b;const vals=data.flatMap(x=>[Number(x.income),Number(x.expense)]);const max=Math.max(100,...vals)*1.15;ctx.font='9px '+cssVar('--font-ui','Inter');ctx.fillStyle=cssVar('--chart-label','#9aa2b2');ctx.strokeStyle=cssVar('--chart-grid','#eef0f5');for(let i=0;i<4;i++){let y=pad.t+ch*i/3;ctx.beginPath();ctx.moveTo(pad.l,y);ctx.lineTo(w-pad.r,y);ctx.stroke();ctx.fillText(money(max*(1-i/3)).replace('R$','').trim(),2,y+3);}if(!data.length){ctx.fillText('Sem movimentações no período',pad.l+10,ch/2);return;}const step=cw/data.length,bw=Math.max(2,Math.min(9,step*.25));data.forEach((d,i)=>{const x=pad.l+i*step+step/2;const inc=Number(d.income),exp=Number(d.expense);ctx.fillStyle=cssVar('--chart-income','#22ae83');ctx.fillRect(x-bw-1,pad.t+ch-inc/max*ch,bw,inc/max*ch);ctx.fillStyle=cssVar('--chart-expense','#eda154');ctx.fillRect(x+1,pad.t+ch-exp/max*ch,bw,exp/max*ch);if(data.length<18||i%3===0){ctx.fillStyle=cssVar('--chart-label','#9aa2b2');ctx.fillText(d.day,x-5,h-7);}});}

function transactionFilterParams(){
  const params=new URLSearchParams();
  if($('#tx-search').value)params.set('search',$('#tx-search').value.trim());
  if($('#tx-kind').value)params.set('kind',$('#tx-kind').value);
  if($('#tx-account').value)params.set('account_id',$('#tx-account').value);
  if($('#tx-category-filter').value)params.set('category',$('#tx-category-filter').value);
  if($('#tx-payment-filter').value)params.set('payment_method_id',$('#tx-payment-filter').value);
  const mode=$('#tx-period-mode').value;
  if(mode==='month'&&$('#tx-month').value){params.set('year',$('#tx-month').value.slice(0,4));params.set('month',Number($('#tx-month').value.slice(5,7)));}
  if(mode==='year'&&$('#tx-year').value)params.set('year',$('#tx-year').value);
  if(mode==='range'){if($('#tx-start-date').value)params.set('start_date',dateInputToISO($('#tx-start-date').value));if($('#tx-end-date').value)params.set('end_date',dateInputToISO($('#tx-end-date').value));}
  return params;
}
async function renderMovements(params){
  const panel=$('#movements-panel');
  // Transfers and fatura payments have no kind/category/payment method/text, so the panel only
  // applies when the list is filtered by account and period.
  if(['kind','category','payment_method_id','search'].some(k=>params.get(k))){panel.classList.add('hidden');return;}
  const [transfers,payments]=await Promise.all([api('/transfers?limit=500'),api('/credit-payments')]);
  const account=Number(params.get('account_id')||0),year=params.get('year'),month=params.get('month'),start=params.get('start_date'),end=params.get('end_date');
  const inPeriod=d=>{const day=String(d).slice(0,10);if(year&&day.slice(0,4)!==String(year).padStart(4,'0'))return false;if(month&&Number(day.slice(5,7))!==Number(month))return false;if(start&&day<start)return false;if(end&&day>end)return false;return true;};
  const rows=[...transfers.map(t=>({type:'transfer',id:t.id,from:t.from_account,to:t.to_account,fromId:t.from_account_id,toId:t.to_account_id,description:t.description,date:t.occurred_at,amount:t.amount})),
    ...payments.map(p=>({type:'payment',id:p.id,from:p.from_account,to:`Fatura de ${p.credit_account}`,fromId:p.from_account_id,toId:p.credit_account_id,description:p.description,date:p.occurred_at,amount:p.amount}))]
    .filter(r=>(!account||r.fromId===account||r.toId===account)&&inPeriod(r.date)).sort((a,b)=>String(b.date).localeCompare(String(a.date))||b.id-a.id);
  panel.classList.toggle('hidden',!rows.length);
  $('#movements-table').innerHTML=rows.map(r=>`<tr><td><span class="tag">${r.type==='transfer'?'Transferência':'Pagamento de fatura'}</span></td><td>${escapeHtml(r.from)} → ${escapeHtml(r.to)}</td><td>${escapeHtml(r.description||'')}</td><td>${fmtDate(r.date)}</td><td><strong>${money(r.amount)}</strong></td><td class="transaction-row-actions"><button class="icon-button danger-icon" title="Excluir" aria-label="Excluir ${r.type==='transfer'?'transferência':'pagamento de fatura'}" data-delete-movement="${r.type}" data-movement-id="${r.id}">🗑</button></td></tr>`).join('');
}
const selectedTx=new Set();
function syncTxSelection(){
  const boxes=$$('[data-tx-pick]'),all=$('#tx-pick-all');
  boxes.forEach(b=>{b.checked=selectedTx.has(b.value);b.closest('tr')?.classList.toggle('selected',b.checked);});
  if(all){all.checked=boxes.length>0&&boxes.every(b=>b.checked);all.indeterminate=!all.checked&&boxes.some(b=>b.checked);}
  const bar=$('#tx-bulk');if(!bar)return;bar.classList.toggle('hidden',selectedTx.size===0);
  $('#tx-bulk-count').textContent=plural(selectedTx.size,'selecionado','selecionados');
}
async function runBulk(body,confirmText){
  if(!selectedTx.size)return;if(confirmText&&!confirm(confirmText))return;
  try{const r=await api('/transactions/bulk',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:[...selectedTx].map(Number),...body})});selectedTx.clear();showNotice(r.message,r.failed?.length?'error':'success');await refreshAll();}catch(err){showNotice(err.message,'error');}
}
async function renderTransactions(){
  const params=transactionFilterParams();
  params.set('page',String(transactionPage));params.set('page_size',String(transactionPageSize));
  const result=await api('/transactions/page?'+params.toString());
  const rows=result.items||[];transactionTotal=Number(result.total||0);transactionPage=Number(result.page||1);transactionPageSize=Number(result.page_size||50);
  $('#transactions-table').innerHTML=rows.map(t=>`<tr class="${selectedTx.has(String(t.id))?'selected':''}"><td class="pick-cell"><input type="checkbox" data-tx-pick value="${t.id}" aria-label="Selecionar ${escapeHtml(t.description)}" ${selectedTx.has(String(t.id))?'checked':''}></td><td><strong>${escapeHtml(t.description)}</strong>${t.installments_total>1?`<div class="muted-small">Compra parcelada</div>`:''}${Number(t.split_count||0)>0?`<div class="muted-small">Dividido em ${t.split_count} categorias</div>`:''}</td><td>${escapeHtml(t.account_name||'')}</td><td><span class="tag">${escapeHtml(t.category)}</span></td><td>${escapeHtml(t.payment_method_display||paymentLabels[t.payment_method]||'—')}</td><td>${fmtDate(t.occurred_at)}</td><td>${colorAmount(t.kind,t.amount)}</td><td class="transaction-row-actions"><button class="icon-button" title="Editar lançamento" aria-label="Editar lançamento" data-edit-tx="${t.id}">✎</button> ${!t.is_opening_balance?`<button class="icon-button" title="Duplicar lançamento" aria-label="Duplicar lançamento" data-duplicate-tx="${t.id}">⧉</button>`:''} <button class="icon-button" title="Excluir lançamento" aria-label="Excluir lançamento" data-delete-tx="${t.id}" data-group="${t.installment_group_id||''}">×</button></td></tr>`).join('');
  $('#tx-empty').classList.toggle('hidden',rows.length>0);
  const net=Number(result.net_total||0);
  $('#tx-totals').innerHTML=transactionTotal?`<span>${plural(transactionTotal,'lançamento','lançamentos')} no filtro</span><span>Entradas <b class="amount-pos">${money(result.income_total)}</b></span><span>Saídas <b class="amount-neg">${money(result.expense_total)}</b></span><span>Resultado <b class="${net<0?'amount-neg':'amount-pos'}">${net<0?'− ':''}${money(Math.abs(net))}</b></span>`:'';
  $('#tx-totals').classList.toggle('hidden',!transactionTotal);
  syncTxSelection();
  renderMovements(params).catch(err=>showNotice(err.message,'error'));
  const from=transactionTotal?((transactionPage-1)*transactionPageSize)+1:0;const to=Math.min(transactionPage*transactionPageSize,transactionTotal);
  $('#tx-page-summary').textContent=transactionTotal?`Mostrando ${from}–${to} de ${transactionTotal} lançamentos`:'Nenhum lançamento para este filtro';
  $('#tx-page-current').textContent=`${transactionPage} / ${result.total_pages||1}`;
  $('#tx-page-prev').disabled=transactionPage<=1;$('#tx-page-next').disabled=transactionPage>=(result.total_pages||1);
}

function creditLimitBar(a){const limit=Number(a.credit_limit),used=Number(a.credit_used),pct=Math.min(100,Math.round(used/limit*100));const level=pct>=100?'danger':pct>=80?'warning':'';return `<div class="limit-box ${level}"><div class="limit-row"><span>Limite do cartão</span><b>${money(a.available_limit)} disponível</b></div><div class="limit-track"><i style="width:${pct}%"></i></div><small>${money(used)} usados de ${money(limit)} (${pct}%) · parcelas futuras incluídas</small></div>`;}
async function renderAccounts(){
  const [summary,allAccounts]=await Promise.all([api('/summary'),api('/accounts?include_inactive=true')]);
  allAccountsCache=allAccounts;
  const rows=allAccounts.filter(a=>a.active&&a.account_type!=='credit_card');
  const archived=allAccounts.filter(a=>!a.active);
  const asset=rows.reduce((s,a)=>s+Number(a.balance),0);
  const credit=summary.credit_statement_overview||{};
  // "closed": already closed and waiting for payment; "open": still receiving purchases.
  const closedBill=credit.current_status==='closed';
  const currentTitle=closedBill?'Fatura fechada':'Fatura aberta';
  const dueText=credit.current_due_date?fmtDate(credit.current_due_date):'não configurado';
  const closeText=credit.current_closing_date?fmtDate(credit.current_closing_date):'';
  const currentDetail=closedBill?`Vence em ${dueText}${closeText?` · fechou em ${closeText}`:''}`:`${closeText?`Fecha em ${closeText} · `:''}vence em ${dueText}`;
  const futurePeriods=credit.future_periods||[];
  const currentForecasts=Number(credit.current_recurring_forecasts_count||0);
  const currentActualItems=Math.max(0,Number(credit.current_items_count||0)-currentForecasts);
  const nextDue=futurePeriods.length?`${plural(futurePeriods.length,'fatura','faturas')}${futurePeriods[0].due_date?` · a próxima vence em ${fmtDate(futurePeriods[0].due_date)}`:''}`:'Nenhuma compra prevista para as próximas faturas';
  const reserves=rows.filter(a=>['savings','investment'].includes(a.account_type)).reduce((s,a)=>s+Number(a.balance),0);
  $('#account-summary').innerHTML=`<article class="stat-card"><div class="stat-head"><span>Saldo total</span><span class="stat-icon green">◆</span></div><strong>${money(asset)}</strong><small>${plural(rows.length,'conta ativa','contas ativas')}</small></article><article class="stat-card"><div class="stat-head"><span>Em contas e carteiras</span><span class="stat-icon violet">▤</span></div><strong>${money(asset-reserves)}</strong><small>Dinheiro para o dia a dia</small></article><article class="stat-card"><div class="stat-head"><span>Reservas e investimentos</span><span class="stat-icon blue">↗</span></div><strong>${money(reserves)}</strong><small>Poupanças e investimentos</small></article>`;
  $('#credit-summary').innerHTML=`<article class="stat-card credit-current-card"><div class="stat-head"><span>${currentTitle}</span><span class="stat-icon green">▣</span></div><strong>${money(credit.current_total)}</strong><small>${currentDetail} · ${plural(currentActualItems,'lançamento','lançamentos')}${currentForecasts?` + ${plural(currentForecasts,'previsão','previsões')}`:''}</small></article><article class="stat-card"><div class="stat-head"><span>Faturas seguintes</span><span class="stat-icon violet">⇢</span></div><strong>${money(credit.future_total)}</strong><small>${nextDue}</small></article><article class="stat-card credit-total-card"><div class="stat-head"><span>Total comprometido</span><span class="stat-icon orange">↗</span></div><strong>${money(credit.total_committed)}</strong><small>${currentTitle} + faturas seguintes (12 ciclos) + valores anteriores em aberto</small></article>`;
  const previousOpen=Number(credit.previous_open||0);
  const overdueNote=$('#credit-overdue-note');
  overdueNote.hidden=previousOpen<=0;
  overdueNote.textContent=previousOpen>0?`Há ${money(previousOpen)} de faturas anteriores ainda não quitadas. Esse valor está incluído no total comprometido, mas separado da fatura atual.`:'';
  const futureHost=$('#credit-future-periods');
  futureHost.innerHTML=futurePeriods.length?`<div class="credit-period-table-wrap"><table class="credit-period-table"><thead><tr><th>FECHAMENTO</th><th>VENCIMENTO</th><th>LANÇAMENTOS</th><th>VALOR</th></tr></thead><tbody>${futurePeriods.map(period=>`<tr><td>${fmtDate(period.closing_date)}</td><td>${period.due_date?fmtDate(period.due_date):'Não configurado'}</td><td>${plural(period.items_count,'item','itens')}${period.installments_count?` · ${plural(period.installments_count,'parcela','parcelas')}`:''}${period.recurrences_count?` · ${plural(period.recurrences_count,'recorrência','recorrências')}`:''}</td><td><strong>${money(period.total)}</strong></td></tr>`).join('')}</tbody></table></div>`:'<div class="empty-state credit-empty">Nenhuma compra, parcela ou recorrência prevista para faturas futuras.</div>';
  $('#accounts-grid').innerHTML=rows.map(a=>`<article class="account-card"><div class="account-card-top"><div class="account-badge">${iconFor(a.account_type)}</div><div class="account-card-tools">${a.is_default?'<span class="tag">PADRÃO</span>':''}<button class="icon-button" data-archive-account="${a.id}" title="Arquivar conta" aria-label="Arquivar conta ${escapeHtml(a.name)}">🗄</button></div></div><h3>${escapeHtml(a.name)}</h3><p>${accountTypes[a.account_type]}${a.default_payment_method_id&&paymentMethods.find(m=>m.id===a.default_payment_method_id)?` · paga com ${escapeHtml(paymentMethods.find(m=>m.id===a.default_payment_method_id).name)}`:''}</p><div class="balance-label">SALDO ATUAL</div><div class="balance">${money(a.balance)}</div>${a.closing_day?`<div class="muted-small">Cartão: fecha dia ${a.closing_day} · vence dia ${a.due_day||'não configurado'}</div>`:''}${a.credit_used!=null&&Number(a.credit_limit)>0?creditLimitBar(a):''}<div class="account-card-footer"><span class="account-initial">Saldo inicial: ${money(a.initial_balance)}</span><div class="account-card-actions"><button data-edit-card-settings="${a.id}">Editar</button><button data-view-account-transactions="${a.id}">Lançamentos</button>${a.closing_day?`<button data-open-statement="${a.id}">Ver fatura</button>`:''}</div></div></article>`).join('')||'<div class="empty-state">Nenhuma conta cadastrada.</div>';
  const archivePanel=$('#archived-accounts-panel');
  archivePanel.classList.toggle('hidden',archived.length===0);
  $('#archived-account-count').textContent=String(archived.length);
  $('#archived-accounts-list').innerHTML=archived.map(a=>`<div class="archived-account-row"><div class="archived-account-icon">${iconFor(a.account_type)}</div><div class="archived-account-info"><strong>${escapeHtml(a.name)}</strong><small>${escapeHtml(accountTypes[a.account_type]||a.account_type)} · Saldo histórico: ${money(a.balance)}</small><span>${a.history_count?`${plural(a.history_count,'registro vinculado','registros vinculados')} · histórico preservado`:'Sem histórico vinculado · pode ser excluída permanentemente'}</span></div><div class="archived-account-actions"><button class="btn btn-light btn-small" data-restore-account="${a.id}">Restaurar</button><button class="btn btn-danger-outline btn-small" data-permanent-delete-account="${a.id}" ${a.can_delete_permanently?'':'disabled title="Há registros financeiros vinculados. Restaure a conta para consultar o histórico; ele não será apagado."'}>Excluir permanentemente</button></div></div>`).join('')||'<div class="empty-state">Nenhuma conta arquivada.</div>';
  const transferButton=$('#open-transfer');if(transferButton&&!transferButton.dataset.bound){transferButton.dataset.bound='1';transferButton.addEventListener('click',()=>openModal('transfer-modal'));}
}
async function renderInvestments(){
  const data=await api('/investments/overview');
  $('#investments-summary').innerHTML=`<article class="stat-card"><div class="stat-head"><span>Total em economias</span><span class="stat-icon green">◈</span></div><strong>${money(data.savings_total)}</strong><small>Reservas e poupanças</small></article><article class="stat-card"><div class="stat-head"><span>Total investido</span><span class="stat-icon violet">↗</span></div><strong>${money(data.investment_total)}</strong><small>Contas do tipo investimento</small></article><article class="stat-card"><div class="stat-head"><span>Total reservado e investido</span><span class="stat-icon blue">◆</span></div><strong>${money(data.combined_total)}</strong><small>Sem duplicar o saldo das contas</small></article>`;
  const renderAccount=(a,kind)=>`<article class="investment-account-card"><div class="investment-account-icon ${kind}">${kind==='savings'?'◈':'↗'}</div><div class="investment-account-main"><strong>${escapeHtml(a.name)}</strong><small>${kind==='savings'?'Economia / reserva':'Investimento'}</small></div><b class="investment-account-balance">${money(a.balance)}</b><div class="investment-account-actions"><button class="btn btn-light btn-small" data-invest-transfer-to="${a.id}">＋ Aplicar / guardar</button><button class="btn btn-light btn-small" data-invest-transfer-from="${a.id}">↗ Resgatar / retirar</button></div></article>`;
  $('#savings-accounts').innerHTML=data.savings_accounts.length?data.savings_accounts.map(a=>renderAccount(a,'savings')).join(''):'<div class="empty-state">Nenhuma conta de economia cadastrada. Crie uma reserva para começar.</div>';
  $('#investment-accounts').innerHTML=data.investment_accounts.length?data.investment_accounts.map(a=>renderAccount(a,'investment')).join(''):'<div class="empty-state">Nenhuma conta de investimento cadastrada. Cadastre uma conta para acompanhar seu patrimônio investido.</div>';
  $('#investment-goals').innerHTML=data.goals.length?data.goals.map(g=>`<div class="investment-goal-row"><div><strong>${escapeHtml(g.name)}</strong><small>${money(g.current_amount)} de ${money(g.target_amount)} · ${g.percent}%</small></div><div class="progress"><i style="width:${g.percent}%"></i></div><b>${money(g.remaining)}</b></div>`).join(''):'<div class="empty-state">Nenhuma meta cadastrada. Você pode criar objetivos na área Metas de economia.</div>';
}

function statementSummary(s){
  const statusText={paid:'✓ Paga',overdue:'Vencida',closed:'Fechada',open:'Aberta'}[s.status]||'';
  const forecast=Number(s.not_yet_charged_total||0),paid=Number(s.settled_total||0);
  const lines=[];
  if(forecast>0)lines.push(`<span>Já no banco <b>${money(s.charged_total)}</b></span><span>Ainda não cobrado <b>${money(forecast)}</b></span>`);
  if(paid>0||s.status==='overdue'||s.status==='closed')lines.push(`<span>Pago ou abatido <b>− ${money(paid)}</b></span><span>Falta pagar <b>${money(s.remaining)}</b></span>`);
  return `<div class="statement-total-head"><span>${forecast>0?'Total previsto da fatura':'Total da fatura'}: ${money(s.total)}</span>${statusText?`<span class="tag statement-status ${s.status}">${statusText}</span>`:''}</div>${lines.length?`<div class="statement-breakdown">${lines.join('')}</div>`:''}${forecast>0?'<small class="statement-total-detail">“Ainda não cobrado” são recorrências previstas e compras com data futura. Compare “Já no banco” com o valor que o app do banco mostra hoje.</small>':''}`;
}
async function loadStatement(){const cardId=$('#statement-modal').dataset.cardId,period=$('#statement-month').value||monthNow();if(!cardId)return;try{const s=await api(`/cards/${cardId}/statement?year=${period.slice(0,4)}&month=${Number(period.slice(5,7))}`);$('#statement-subtitle').textContent=`Período ${fmtDate(s.period_start)} a ${fmtDate(s.period_end)} · Vencimento ${s.due_date?fmtDate(s.due_date):'não informado'}`;$('#statement-total').innerHTML=statementSummary(s);$('#statement-items').innerHTML=s.items.map(t=>`<tr><td><strong>${escapeHtml(t.description)}</strong> ${t.is_forecast?'<span class="tag forecast-tag">PREVISTO</span>':''}<div class="muted-small">${escapeHtml(t.category)}${t.is_forecast?' · recorrência prevista, ainda não cobrada':''}</div></td><td>${fmtDate(t.occurred_at)}</td><td class="${t.kind==='income'?'amount-pos':''}">${t.kind==='income'?'+ ':''}${money(t.amount)}</td></tr>`).join('')+(s.payments||[]).map(p=>`<tr class="statement-payment-row"><td><strong>Pagamento da fatura</strong><div class="muted-small">Pago com ${escapeHtml(p.from_account)}</div></td><td>${fmtDate(p.date)}</td><td class="amount-pos">− ${money(p.amount)}</td></tr>`).join('')||'<tr><td colspan="3" class="empty-state">Nenhuma compra ou recorrência neste ciclo.</td></tr>';}catch(e){showNotice(e.message,'error');}}
let lastReconciliation=null;
function renderReconciliationResult(result){
  lastReconciliation=result;
  const host=$('#statement-reconciliation-result');
  const labels={matched:'Confere',matched_group:'Confere pela soma',matched_forecast:'Recorrência já cobrada',only_nubank:'Só no Nubank'};
  const review=item=>item.confidence==='medium'||item.confidence==='low';
  const bankRows=result.bank_items.map(item=>`<tr class="recon-${item.status}"><td><strong>${escapeHtml(item.title)}</strong><div class="muted-small"><span class="recon-status recon-status-${item.status}">${labels[item.status]||item.status}</span>${item.suggested_for?` · sugerido para “${escapeHtml(item.suggested_for)}”`:''}${item.luca_title?` · Luca: ${escapeHtml(item.luca_title)}${item.luca_date?` (${fmtDate(item.luca_date)})`:''}`:''}${review(item)?' <span class="tag recon-review">Confira</span>':''}</div>${(item.notes||[]).map(n=>`<div class="recon-note">${escapeHtml(n)}</div>`).join('')}</td><td>${fmtDate(item.date)}</td><td>${item.kind==='income'?'+ ':''}${money(item.amount)}</td><td>${item.status==='only_nubank'?`<label class="recon-pick"><input type="checkbox" data-recon-pick value="${escapeHtml(item.bank_key)}" data-amount="${item.amount}" data-date="${item.date}" data-title="${escapeHtml(item.title)}" data-kind="${item.kind}"> selecionar</label> `:''}${item.linked?`<button class="text-button" data-recon-unlink="${item.luca_id}">Desfazer agrupamento</button>`:''}${item.status==='only_nubank'?`<button class="text-button" data-recon-add data-title="${escapeHtml(item.title)}" data-date="${item.date}" data-amount="${item.amount}" data-kind="${item.kind}">Cadastrar</button>`:''}${item.move_luca_id?`<button class="text-button" data-recon-move="${item.move_luca_id}" data-date="${item.suggested_date}" data-title="${escapeHtml(item.luca_title||'')}">Mudar para ${fmtDate(item.suggested_date).slice(0,5)}</button>`:''}</td></tr>`).join('');
  const lucaRows=result.luca_only.map(item=>`<tr><td><strong>${escapeHtml(item.title)}</strong><div class="muted-small">Não encontrado no CSV</div></td><td>${fmtDate(item.date)}</td><td>${item.kind==='income'?'+ ':''}${money(item.amount)}</td><td><button class="text-button" data-edit-tx="${item.id}">Conferir</button> <button class="text-button danger-text" data-recon-delete="${item.id}" data-title="${escapeHtml(item.title)}" data-amount="${item.amount}">Excluir</button></td></tr>`).join('');
  const unexplained=Number(result.unexplained_difference||0);
  const explanation=(result.explanation||[]).map(e=>`<li><span>${escapeHtml(e.label)}</span><strong>${Number(e.amount)>0?'+ ':Number(e.amount)<0?'− ':''}${money(Math.abs(Number(e.amount)))}</strong></li>`).join('');
  const pending=(result.pending_forecasts||[]).map(f=>`<li><span>${escapeHtml(f.title)} · ${fmtDate(f.date)}</span><strong>${money(f.amount)}</strong></li>`).join('');
  const c=result.counts;
  const lucaExpenses=result.luca_only.filter(i=>i.kind==='expense');
  const suggestions=(result.suggestions||[]).map((sg,index)=>`<div class="recon-suggestion" data-suggestion="${index}"><div><strong>“${escapeHtml(sg.luca_title)}” · ${money(sg.luca_amount)} (${fmtDate(sg.luca_date)})</strong>${sg.exact?' <span class="tag">soma exata</span>':' <span class="tag recon-review">aproximado</span>'}<div class="muted-small">Parece a soma de ${sg.lines.length} compras do banco: ${money(sg.bank_sum)}${Math.abs(Number(sg.difference))>=0.005?` · diferença de ${money(Math.abs(Number(sg.difference)))} (${Number(sg.difference)>0?'a mais no Luca — parte paga fora do cartão?':'a mais no banco'})`:''}</div><ul>${sg.lines.map((l,li)=>`<li><label class="recon-pick"><input type="checkbox" data-sg-line="${index}" value="${escapeHtml(sg.bank_keys[li])}" data-amount="${l.amount}" checked> ${fmtDate(l.date).slice(0,5)} · ${escapeHtml(l.title)}</label><strong>${money(l.amount)}</strong></li>`).join('')}</ul><div class="muted-small recon-sg-total" data-sg-total="${index}">Desmarque o que não fez parte de “${escapeHtml(sg.luca_title)}”.</div></div><div class="recon-suggestion-actions"><button class="btn btn-primary btn-small" data-recon-accept="${index}">Confirmar</button><button class="btn btn-light btn-small" data-recon-dismiss="${index}">Ignorar</button></div></div>`).join('');
  const groupPanel=(c.only_nubank&&lucaExpenses.length)?`<div class="recon-group-panel"><h4>Agrupar compras do banco em um lançamento seu</h4><p class="muted-small">Marque “selecionar” nas linhas “Só no Nubank” da tabela abaixo e escolha o lançamento do Luca que representa essas compras (por exemplo, tudo o que você consumiu num rolê). O Luca lembra desse agrupamento nas próximas comparações.</p><div class="recon-group-row"><select id="recon-group-target">${lucaExpenses.map(i=>`<option value="${i.id}" data-amount="${i.amount}">${escapeHtml(i.title)} · ${money(i.amount)} · ${fmtDate(i.date).slice(0,5)}</option>`).join('')}</select><span id="recon-group-sum" class="muted-small">Nenhuma linha marcada</span><button class="btn btn-primary btn-small" id="recon-group-save" type="button" disabled>Agrupar</button></div></div>`:'';
  host.innerHTML=`<div class="reconcile-summary"><div><span>Nubank (CSV)</span><strong>${money(result.bank_total)}</strong></div><div><span>Luca (Ver fatura)</span><strong>${money(result.luca_total)}</strong><small class="muted-small">lançado ${money(result.luca_launched_total)} + previsto ${money(result.luca_forecast_total)}</small></div><div><span>Diferença</span><strong>${money(result.difference)}</strong></div></div>
  <div class="recon-explain"><h4>${Math.abs(Number(result.difference))<0.005?'Os totais são iguais':`Por que o Nubank está ${money(Math.abs(Number(result.difference)))} ${Number(result.difference)>0?'acima':'abaixo'} do Luca`}</h4>${explanation?'<p class="muted-small recon-legend">+ deixa o Nubank maior · − deixa o Luca maior</p>':''}${explanation?`<ul>${explanation}</ul>`:'<p class="muted-small">Os dois totais são iguais.</p>'}<p class="recon-unexplained ${Math.abs(unexplained)<0.005?'ok':'warn'}">${Math.abs(unexplained)<0.005?'✓ Diferença totalmente explicada':'⚠ Diferença sem explicação: '+money(unexplained)}</p></div>
  <p class="muted-small">${plural(c.matched,'confere','conferem')} · ${c.matched_group} pela soma · ${plural(c.matched_forecast,'recorrência já cobrada','recorrências já cobradas')} · ${c.only_nubank} só no Nubank · ${c.only_luca} só no Luca${c.to_review?` · ${c.to_review} para conferir`:''}. Linhas ignoradas (pagamentos e linhas inválidas): ${c.ignored_rows}${c.outside_period?` · fora deste ciclo: ${c.outside_period}`:''}.</p>
  ${suggestions?`<h4>Sugestões de agrupamento</h4><p class="muted-small">Lançamentos seus que parecem ser a soma de várias compras do banco do mesmo dia ou da madrugada seguinte. Confirme para o Luca lembrar.</p>${suggestions}`:''}
  ${groupPanel}
  <h4>Transações do CSV</h4>${c.only_nubank?`<div class="recon-select-bar"><button class="btn btn-light btn-small" type="button" id="recon-select-all">Selecionar todas que faltam no Luca</button><span class="muted-small" id="recon-select-count">Nenhuma selecionada</span><button class="btn btn-primary btn-small" type="button" id="recon-import" disabled>Cadastrar selecionadas no Luca</button></div>`:''}<div class="table-wrap"><table><thead><tr><th>NUBANK / SITUAÇÃO</th><th>DATA</th><th>VALOR</th><th>AÇÃO</th></tr></thead><tbody>${bankRows||'<tr><td colspan="4">Nenhuma transação do banco neste ciclo.</td></tr>'}</tbody></table></div>
  <h4>Lançamentos do Luca sem correspondência</h4><div class="table-wrap"><table><thead><tr><th>LANÇAMENTO</th><th>DATA</th><th>VALOR</th><th>AÇÃO</th></tr></thead><tbody>${lucaRows||'<tr><td colspan="4">Todos os lançamentos do Luca foram encontrados no CSV.</td></tr>'}</tbody></table></div>
  ${pending?`<h4>Previstos ainda não cobrados pelo banco</h4><ul class="recon-pending">${pending}</ul><p class="muted-small">Recorrências que vencem até o fim deste ciclo. Não são divergências: o banco ainda não cobrou.</p>`:''}`;
}
// One-click fixes from the comparison: move a Luca entry to the statement the bank used, or delete it.
$('#statement-reconciliation-result').addEventListener('click',async e=>{
  const move=e.target.closest('[data-recon-move]'),del=e.target.closest('[data-recon-delete]');
  const accept=e.target.closest('[data-recon-accept]'),dismiss=e.target.closest('[data-recon-dismiss]'),unlink=e.target.closest('[data-recon-unlink]'),save=e.target.closest('#recon-group-save');
  const cardId=$('#statement-modal').dataset.cardId,rerun=()=>$('#statement-reconciliation-form').requestSubmit();
  if(dismiss){dismiss.closest('.recon-suggestion')?.classList.add('hidden');return;}
  if(accept||unlink||save){
    try{
      if(accept){const index=accept.dataset.reconAccept,sg=lastReconciliation.suggestions[Number(index)];const keys=$$(`[data-sg-line="${index}"]:checked`).map(el=>el.value);if(!keys.length){showNotice('Marque pelo menos uma compra do banco.','error');return;}const r=await api(`/cards/${cardId}/reconciliation/links`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({transaction_id:sg.luca_id,bank_keys:keys})});showNotice(r.message);}
      else if(unlink){const r=await api(`/cards/${cardId}/reconciliation/links/${unlink.dataset.reconUnlink}`,{method:'DELETE'});showNotice(r.message);}
      else{const keys=$$('[data-recon-pick]:checked').map(el=>el.value);const target=$('#recon-group-target');if(!keys.length||!target)return;const r=await api(`/cards/${cardId}/reconciliation/links`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({transaction_id:Number(target.value),bank_keys:keys})});showNotice(r.message);}
      rerun();
    }catch(err){showNotice(err.message,'error');}
    return;
  }
  if(!move&&!del)return;
  try{
    if(move){
      if(!confirm(`Mudar a data de “${move.dataset.title}” para ${fmtDate(move.dataset.date)}? Assim ele entra na mesma fatura em que o banco cobrou.`))return;
      await api(`/transactions/${move.dataset.reconMove}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({occurred_at:move.dataset.date+'T12:00:00'})});
      showNotice('Data alterada. Comparação atualizada.');
    }else{
      if(!confirm(`Excluir “${del.dataset.title}” (${money(del.dataset.amount)})? Ele não existe no CSV do banco. Esta ação não pode ser desfeita.`))return;
      await api(`/transactions/${del.dataset.reconDelete}`,{method:'DELETE'});
      showNotice('Lançamento excluído. Comparação atualizada.');
    }
    await loadStatement();
    $('#statement-reconciliation-form').requestSubmit();
    refreshAll().catch(()=>{});
  }catch(err){showNotice(err.message,'error');}
});
function updateReconSelection(){const picked=$$('[data-recon-pick]:checked'),count=$('#recon-select-count'),button=$('#recon-import');if(!count||!button)return;const net=picked.reduce((t,el)=>t+(el.dataset.kind==='income'?-1:1)*Number(el.dataset.amount||0),0);count.textContent=picked.length?`${plural(picked.length,'selecionada','selecionadas')} · ${money(net)}`:'Nenhuma selecionada';button.disabled=!picked.length;}
$('#statement-reconciliation-result').addEventListener('click',async e=>{
  if(e.target.closest('#recon-select-all')){const boxes=$$('[data-recon-pick]'),all=boxes.every(b=>b.checked);boxes.forEach(b=>{b.checked=!all;});boxes[0]?.dispatchEvent(new Event('change',{bubbles:true}));updateReconSelection();return;}
  if(!e.target.closest('#recon-import'))return;
  const picked=$$('[data-recon-pick]:checked');if(!picked.length)return;
  const lines=picked.map(el=>({date:el.dataset.date,title:el.dataset.title,amount:el.dataset.amount,kind:el.dataset.kind}));
  if(!confirm(`Cadastrar ${plural(lines.length,'lançamento','lançamentos')} no crédito desta conta? As categorias são sugeridas pelo histórico e você pode editá-las depois. “Parcela 1/N” cria o parcelamento inteiro.`))return;
  try{const r=await api(`/cards/${$('#statement-modal').dataset.cardId}/reconciliation/import`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({lines})});showNotice(r.message);await loadStatement();$('#statement-reconciliation-form').requestSubmit();refreshAll().catch(()=>{});}catch(err){showNotice(err.message,'error');}
});
$('#statement-reconciliation-result').addEventListener('change',e=>{
  if(e.target.matches('[data-sg-line]')){const index=e.target.dataset.sgLine,sg=lastReconciliation.suggestions[Number(index)],sum=$$(`[data-sg-line="${index}"]:checked`).reduce((t,el)=>t+Number(el.dataset.amount||0),0),gap=Number(sg.luca_amount)-sum;$(`[data-sg-total="${index}"]`).textContent=`Marcadas: ${money(sum)}${Math.abs(gap)>=0.005?` · diferença de ${money(Math.abs(gap))} ${gap>0?'a mais no Luca':'a mais no banco'}`:' · soma exata'}`;return;}
  if(!e.target.matches('[data-recon-pick],#recon-group-target'))return;
  const picked=$$('[data-recon-pick]:checked'),sum=picked.reduce((total,el)=>total+Number(el.dataset.amount||0),0);
  updateReconSelection();
  const target=$('#recon-group-target'),label=$('#recon-group-sum'),button=$('#recon-group-save');if(!label||!button)return;
  const targetAmount=Number(target?.selectedOptions[0]?.dataset.amount||0),gap=targetAmount-sum;
  label.textContent=picked.length?`${plural(picked.length,'linha marcada','linhas marcadas')}: ${money(sum)}${Math.abs(gap)>=0.005?` · diferença de ${money(Math.abs(gap))} ${gap>0?'a mais no Luca':'a mais no banco'}`:' · soma exata'}`:'Nenhuma linha marcada';
  button.disabled=!picked.length;
});
$('#statement-reconciliation-form').addEventListener('submit',async e=>{
  e.preventDefault();const form=e.currentTarget,file=form.elements.file.files[0],cardId=$('#statement-modal').dataset.cardId,period=$('#statement-month').value||monthNow();
  if(!file||!cardId)return;const data=new FormData();data.append('file',file);
  const button=form.querySelector('button[type=submit]');button.disabled=true;button.textContent='Conferindo…';
  try{const result=await api(`/cards/${cardId}/reconciliation/preview?year=${period.slice(0,4)}&month=${Number(period.slice(5,7))}`,{method:'POST',body:data});renderReconciliationResult(result);}
  catch(err){showNotice(err.message,'error');}
  finally{button.disabled=false;button.textContent='Comparar CSV';}
});
async function renderBudgets(){const period=$('#budget-month').value||monthNow();const rows=await api(`/budgets?year=${period.slice(0,4)}&month=${Number(period.slice(5,7))}`);$('#budgets-grid').innerHTML=rows.map(b=>{const pct=Math.min(100,Number(b.percent));const over=Number(b.percent)>100;return `<article class="budget-card ${over?'budget-danger':''}"><div class="budget-top"><h3>${escapeHtml(b.category)}</h3><button class="icon-button" data-delete-budget="${b.id}">×</button></div><div class="budget-numbers"><span>Gasto: <strong>${money(b.spent)}</strong></span><span>Limite: <strong>${money(b.amount)}</strong></span></div><div class="progress"><i style="width:${pct}%"></i></div><div class="budget-footer"><span>${b.percent}% utilizado</span><b>${over?'Limite ultrapassado':`Restam ${money(b.remaining)}`}</b></div></article>`}).join('')||'<div class="empty-state">Nenhum limite neste mês. Crie limites para suas categorias ou use “Copiar do mês anterior”.</div>';}
async function renderGoals(){const rows=await api('/goals');$('#goals-grid').innerHTML=rows.map(g=>`<article class="goal-card"><div class="goal-top"><h3>${escapeHtml(g.name)}</h3><div class="goal-actions"><button class="goal-action" data-goal-move="${g.id}" data-goal-name="${escapeHtml(g.name)}">＋ Atualizar</button><button class="icon-button" data-archive-goal="${g.id}" data-goal-name="${escapeHtml(g.name)}" title="Arquivar meta" aria-label="Arquivar meta ${escapeHtml(g.name)}">×</button></div></div><div class="goal-value">${money(g.current_amount)}</div><div class="goal-caption">de ${money(g.target_amount)} · ${g.percent}% concluído</div><div class="progress"><i style="width:${g.percent}%"></i></div><div class="goal-footer"><span>${g.target_date?`Meta: ${fmtDate(g.target_date)}`:'Sem data definida'}</span><b>Faltam ${money(g.remaining)}</b></div></article>`).join('')||'<div class="empty-state">Você ainda não criou uma meta. Que tal começar por uma reserva?</div>';}
async function renderRecurring(){
  const rows=await api('/recurring?include_inactive=true');
  const activeCount=rows.filter(r=>r.active).length,pausedCount=rows.length-activeCount;
  const host=$('#recurring-table');
  const filter=$('#recurring-status-filter')?.value||'active';
  const visible=rows.filter(r=>filter==='all'||(filter==='active'?r.active:!r.active));
  host.innerHTML=visible.map(r=>`<tr class="${r.active?'':'recurring-paused'}"><td><strong>${escapeHtml(r.description)}</strong><div class="muted-small">${r.kind==='income'?'Receita':'Despesa'} · ${escapeHtml(r.category)}</div></td><td>${escapeHtml(r.account_name)}</td><td>${escapeHtml(r.payment_method_display||r.payment_method||'—')}</td><td>${({weekly:'Semanal',monthly:'Mensal',yearly:'Anual'})[r.frequency]}</td><td>${fmtDate(r.next_due_date)}</td><td>${money(r.amount)}</td><td><span class="recurring-status ${r.active?'is-active':'is-paused'}">${r.active?'Ativa':'Pausada'}</span></td><td class="recurring-actions"><button class="icon-button" data-edit-recurring="${r.id}" title="Editar recorrência" aria-label="Editar ${escapeHtml(r.description)}">✎</button><button class="btn btn-light btn-small" data-toggle-recurring="${r.id}" data-active="${r.active?'true':'false'}" data-next-due="${r.next_due_date}">${r.active?'Pausar':'Reativar'}</button></td></tr>`).join('')||`<tr><td colspan="8" class="empty-state">${filter==='paused'?'Nenhuma recorrência pausada.':'Nenhuma recorrência encontrada.'}</td></tr>`;
  const note=$('#recurring-count-note');if(note)note.textContent=`${plural(activeCount,'ativa','ativas')}${pausedCount?` · ${plural(pausedCount,'pausada','pausadas')}`:''}.`;
}
async function renderCategories(){
  const all=await api('/categories?include_inactive=true');
  categories=all.filter(c=>c.active);fillCategorySelect($('#tx-form-category'));fillCategorySelect($('#budget-category'));fillCategorySelect($('#recurring-category'));fillCategoryFilter();
  const active=all.filter(c=>c.active),archived=all.filter(c=>!c.active);
  $('#category-count').textContent=plural(active.length,'ativa','ativas');
  $('#category-list').innerHTML=active.length?active.map(c=>`<div class="category-item"><div><strong>${escapeHtml(c.name)}</strong><small>${c.usage_count?`${plural(c.usage_count,'uso','usos')} em lançamentos, limites ou recorrências`:'Ainda não usada'}</small></div><button class="icon-button danger-icon" data-archive-category="${c.id}" title="Arquivar categoria" aria-label="Arquivar ${escapeHtml(c.name)}">×</button></div>`).join(''):'<div class="empty-state">Nenhuma categoria ativa.</div>';
  $('#archived-category-list').innerHTML=archived.length?archived.map(c=>`<div class="category-item archived"><div><strong>${escapeHtml(c.name)}</strong><small>${plural(c.usage_count,'uso histórico preservado','usos históricos preservados')}</small></div><button class="btn btn-light btn-small" data-restore-category="${c.id}">Reativar</button></div>`).join(''):'<div class="empty-state">Nenhuma categoria arquivada.</div>';
}

const friendStatusLabels={open:'Em aberto',partial:'Parcial',overdue:'Atrasado',due_today:'Vence hoje',due_soon:'Próximo do vencimento',settled:'Quitado'};
const notifiedFriendReminders=new Set();
async function getFriendReminders(){return api('/friends/reminders');}
async function renderFriendReminderBanner(target='#friend-reminders'){
  const el=$(target);if(!el)return;
  const reminders=await getFriendReminders();
  if(!reminders.items.length){el.classList.add('hidden');el.innerHTML='';return;}
  el.classList.remove('hidden');
  el.innerHTML=`<div class="reminder-heading"><div><strong>Você tem ${plural(reminders.count,'lembrete pendente','lembretes pendentes')}</strong><p>Confira cobranças e pagamentos com data de lembrete atingida.</p></div><span class="reminder-count">${reminders.count}</span></div><div class="reminder-list">${reminders.items.map(item=>`<div class="reminder-item"><div><strong>${escapeHtml(item.person_name)} · ${escapeHtml(item.description)}</strong><small>${item.direction==='receivable'?'Você tem a receber':'Você precisa pagar'} · ${item.due_date?`Vencimento ${fmtDate(item.due_date)}`:'Sem vencimento definido'}</small></div><b>${money(item.remaining_amount)}</b><button class="btn btn-light" data-reminder-done="${item.id}">Dispensar hoje</button></div>`).join('')}</div>`;
}
async function notifyFriendReminders(){
  if(!('Notification' in window)||Notification.permission!=='granted')return;
  try{const reminders=await getFriendReminders();for(const item of reminders.items){if(notifiedFriendReminders.has(item.id))continue;notifiedFriendReminders.add(item.id);const direction=item.direction==='receivable'?'A receber':'A pagar';const n=new Notification(`Luca · ${direction}`,{body:`${item.person_name}: ${item.description} — ${money(item.remaining_amount)}`,tag:`luca-friend-${item.id}`});n.onclick=()=>{window.focus();navigate('friends');n.close();};}}catch(err){console.warn('Não foi possível verificar os lembretes.',err);}
}
async function renderFriends(){
  const data=await api('/friends/overview?include_settled=true');
  $('#friends-summary').innerHTML=`<article class="stat-card"><div class="stat-head"><span>Total a receber</span><span class="stat-icon green">↙</span></div><strong>${money(data.receivable_total)}</strong><small>Valores pendentes de retorno</small></article><article class="stat-card"><div class="stat-head"><span>Total a pagar</span><span class="stat-icon orange">↗</span></div><strong>${money(data.payable_total)}</strong><small>Compromissos pendentes</small></article><article class="stat-card"><div class="stat-head"><span>Saldo líquido</span><span class="stat-icon blue">⇄</span></div><strong>${money(data.net_total)}</strong><small>A receber menos a pagar</small></article><article class="stat-card"><div class="stat-head"><span>Registros em aberto</span><span class="stat-icon violet">◷</span></div><strong>${data.open_count}</strong><small>Compromissos ainda não quitados</small></article>`;
  $('#friends-people').innerHTML=data.people.length?data.people.map(person=>`<button type="button" class="friend-person-row friend-person-select" data-select-friend="${escapeHtml(person.person_name)}"><span class="friend-person-avatar">${escapeHtml(person.person_name.trim().charAt(0).toUpperCase())}</span><span class="friend-person-meta"><strong>${escapeHtml(person.person_name)}</strong><small>${plural(person.open_items,'compromisso em aberto','compromissos em aberto')}</small><span>Receber: ${money(person.receivable)} · Pagar: ${money(person.payable)}</span></span><b class="${Number(person.net)>=0?'amount-pos':'amount-neg'}">${Number(person.net)>=0?'+':'−'}${money(Math.abs(Number(person.net)))}</b></button>`).join(''):'<div class="empty-state">Seus amigos aparecerão aqui quando você cadastrar o primeiro registro.</div>';

  const personFilter=$('#friend-person-filter');
  const selectedPerson=personFilter?.value||'';
  const names=[...new Set(data.people.map(person=>person.person_name))];
  if(personFilter){
    personFilter.innerHTML='<option value="">Selecione uma pessoa</option>'+names.map(name=>`<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join('');
    if(names.some(name=>name.toLocaleLowerCase('pt-BR')===selectedPerson.toLocaleLowerCase('pt-BR')))personFilter.value=selectedPerson;
  }
  const selected=personFilter?.value||'';
  renderFriendPersonReport(data,selected);

  const filter=$('#friend-filter')?.value||'open';
  let entries=data.entries;
  if(selected)entries=entries.filter(item=>item.person_name.toLocaleLowerCase('pt-BR')===selected.toLocaleLowerCase('pt-BR'));
  if(filter==='open')entries=entries.filter(x=>x.remaining_cents>0);
  if(filter==='receivable')entries=entries.filter(x=>x.direction==='receivable'&&x.remaining_cents>0);
  if(filter==='payable')entries=entries.filter(x=>x.direction==='payable'&&x.remaining_cents>0);
  if(filter==='overdue')entries=entries.filter(x=>x.status==='overdue');
  $('#friends-entries-table').innerHTML=entries.map(item=>`<tr><td><strong>${escapeHtml(item.person_name)}</strong><div class="muted-small">${escapeHtml(item.description)}</div></td><td><span class="friend-direction ${item.direction}">${item.direction==='receivable'?'A receber':'A pagar'}</span></td><td>${fmtDate(item.due_date)}</td><td>${money(item.amount)}</td><td>${money(item.settled_amount)}</td><td><strong>${money(item.remaining_amount)}</strong></td><td><span class="friend-status ${item.status}">${friendStatusLabels[item.status]||item.status}</span></td><td class="friend-actions">${item.remaining_cents>0?`<button class="btn btn-primary btn-small" data-friend-settle="${item.id}" data-friend-remaining="${item.remaining_amount}" data-friend-person="${escapeHtml(item.person_name)}" data-friend-direction="${item.direction}">Registrar</button>`:''}<button class="icon-button" title="Histórico" data-friend-history="${item.id}" data-friend-history-person="${escapeHtml(item.person_name)}">◷</button><button class="icon-button" title="Editar" data-friend-edit="${item.id}">✎</button>${item.settled_cents===0?`<button class="icon-button danger-icon" title="Excluir" data-friend-delete="${item.id}">×</button>`:''}</td></tr>`).join('');
  $('#friends-empty').classList.toggle('hidden',entries.length>0);
  await renderFriendReminderBanner();
  await notifyFriendReminders();
}
function renderFriendPersonReport(data,personName){
  const content=$('#friend-person-report-content'),printButton=$('#friend-print-report');
  if(!personName){content.innerHTML='<div class="empty-state">Selecione uma pessoa para ver o resumo individual.</div>';if(printButton)printButton.disabled=true;return;}
  const entries=data.entries.filter(item=>item.person_name.toLocaleLowerCase('pt-BR')===personName.toLocaleLowerCase('pt-BR'));
  const receivable=entries.filter(item=>item.direction==='receivable').reduce((sum,item)=>sum+item.remaining_cents,0);
  const payable=entries.filter(item=>item.direction==='payable').reduce((sum,item)=>sum+item.remaining_cents,0);
  const open=entries.filter(item=>item.remaining_cents>0).length;
  const overdue=entries.filter(item=>item.status==='overdue').length;
  const net=receivable-payable;
  const sorted=[...entries].sort((a,b)=>(a.due_date||'9999-12-31').localeCompare(b.due_date||'9999-12-31'));
  const statusText={open:'Em aberto',partial:'Parcial',overdue:'Atrasado',due_today:'Vence hoje',due_soon:'Próximo do vencimento',settled:'Quitado'};
  const rows=sorted.map(item=>`<tr><td><strong>${escapeHtml(item.description)}</strong></td><td>${item.direction==='receivable'?'A receber':'A pagar'}</td><td>${item.due_date?fmtDate(item.due_date):'Sem vencimento'}</td><td>${money(item.amount)}</td><td>${money(item.settled_amount)}</td><td><strong>${money(item.remaining_amount)}</strong></td><td>${statusText[item.status]||item.status}</td></tr>`).join('');
  content.innerHTML=`<div class="friend-report-print-heading"><div><h2>Resumo de acertos — ${escapeHtml(personName)}</h2><p>Gerado em ${new Date().toLocaleDateString('pt-BR')}</p></div></div><div class="friend-report-stats"><article><small>Essa pessoa deve a você</small><strong class="amount-pos">${money(receivable/100)}</strong></article><article><small>Você deve a essa pessoa</small><strong class="amount-neg">${money(payable/100)}</strong></article><article><small>Saldo líquido</small><strong>${net>=0?'+':'−'}${money(Math.abs(net)/100)}</strong></article><article><small>Em aberto / atrasados</small><strong>${open} / ${overdue}</strong></article></div><div class="friend-report-list"><h4>Compromissos cadastrados (${entries.length})</h4><div class="table-wrap"><table><thead><tr><th>DESCRIÇÃO</th><th>TIPO</th><th>VENCIMENTO</th><th>VALOR ORIGINAL</th><th>QUITADO</th><th>PENDENTE</th><th>STATUS</th></tr></thead><tbody>${rows||'<tr><td colspan="7" class="empty-state">Nenhum compromisso cadastrado para esta pessoa.</td></tr>'}</tbody></table></div></div><p class="friend-report-footnote">O resumo considera os registros do controle de acertos entre pessoas. Cada nova baixa cria uma movimentação bancária vinculada, na conta e na data informadas. Registros antigos permanecem no histórico sem lançamento retroativo, para evitar duplicidade. O livro ainda não agenda cobranças recorrentes automaticamente; compromissos repetidos precisam ser registrados separadamente.</p>`;
  if(printButton)printButton.disabled=false;
}

async function openFriendEdit(entryId){
  const overview=await api('/friends/overview?include_settled=true');const item=overview.entries.find(e=>e.id===entryId);if(!item)return;
  const f=$('#friend-entry-form');f.reset();f.editing_id.value=item.id;f.person_name.value=item.person_name;f.person_name.readOnly=true;f.direction.value=item.direction;f.direction.disabled=true;f.description.value=item.description;f.amount.value=item.amount;f.due_date.value=isoDateToBR(item.due_date);f.remind_on.value=isoDateToBR(item.remind_on);f.reminder_enabled.checked=item.reminder_enabled;f.notes.value=item.notes||'';$('#friend-entry-options').open=!!(item.due_date||item.remind_on||item.notes||item.reminder_enabled);$('#friend-entry-modal-title').textContent='Editar acerto';openModal('friend-entry-modal');
}
async function showFriendHistory(entryId,person){
  const rows=await api(`/friends/entries/${entryId}/settlements`);$('#friend-history-title').textContent=`Pagamentos · ${person}`;$('#friend-history-list').innerHTML=rows.length?rows.map(r=>`<div class="friend-history-row"><div><strong>${money(r.amount)}</strong><small>${fmtDate(r.settled_at)}${r.description?` · ${escapeHtml(r.description)}`:''}</small>${r.account_name?`<small class="muted-small">Lançamento em ${escapeHtml(r.account_name)}</small>`:''}</div><div class="friend-history-actions"><span class="tag">${r.transaction_id?'Movimentação vinculada':'Sem lançamento bancário vinculado'}</span><button type="button" class="btn btn-light btn-small" data-friend-settlement-undo="${r.id}" data-friend-entry="${entryId}" data-friend-person="${escapeHtml(person)}">Desfazer baixa</button></div></div>`).join(''):'<div class="empty-state">Nenhum pagamento parcial ou total registrado ainda.</div>';openModal('friend-history-modal');
}

async function renderReports(){const period=$('#report-month').value||monthNow();const [r,trend]=await Promise.all([api(`/reports/monthly?year=${period.slice(0,4)}&month=${Number(period.slice(5,7))}&realized_until=${todayISO()}`),api('/reports/trend?months=6')]);$('#report-income').textContent=money(r.income_total);$('#report-expense').textContent=money(r.expense_total);$('#report-result').textContent=money(r.monthly_result);$('#report-result').style.color=Number(r.monthly_result)<0?cssVar('--negative','#dc7777'):cssVar('--ink','#182238');const catTotal=r.expenses_by_category.reduce((a,c)=>a+Number(c.amount),0);$('#report-categories').innerHTML=r.expenses_by_category.map((c,i)=>`<div class="report-cat"><span><i class="cat-dot" style="background:${i<7?CATEGORY_COLORS[i]:'#6f7a8f'}"></i>${escapeHtml(c.category)}</span><b>${money(c.amount)} <small>${catTotal?(Number(c.amount)/catTotal*100).toLocaleString('pt-BR',{maximumFractionDigits:1}):0}%</small></b></div>`).join('')||'<div class="empty-state">Sem despesas neste período.</div>';drawCategoryChart($('#category-chart'),r.expenses_by_category);drawTrendChart($('#trend-chart'),trend);await renderMonthlyReview(period);}
async function renderMonthlyReview(period){const data=await api(`/monthly-review?period=${encodeURIComponent(period)}`);const checks=data.checks||{};$$('[data-review-check]').forEach(input=>{input.checked=!!checks[input.dataset.reviewCheck];});$('#monthly-review-notes').value=data.notes||'';$('#monthly-review-progress').textContent=`${data.completed||0} de ${data.total||5} concluídas`;$('#monthly-review-saved').textContent=data.updated_at?`Última atualização: ${fmtDate(data.updated_at.slice(0,10))}`:'As marcações ficam salvas neste perfil.';}
async function saveMonthlyReview(){const period=$('#report-month').value||monthNow();const checks={};$$('[data-review-check]').forEach(input=>checks[input.dataset.reviewCheck]=input.checked);const saved=await api('/monthly-review',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({period,checks,notes:$('#monthly-review-notes').value})});$('#monthly-review-progress').textContent=`${saved.completed} de ${saved.total} concluídas`;$('#monthly-review-saved').textContent='Salvo agora';}
const CATEGORY_COLORS=['#6b60dc','#21a77b','#eda154','#5b8def','#d77891','#8a9dba','#9b83cf'];
// The donut used to draw only the 7 largest categories and left a gap; the rest now become “Outras”.
function groupCategories(rows){const top=rows.slice(0,7);const rest=rows.slice(7);if(rest.length)top.push({category:`Outras (${rest.length})`,amount:rest.reduce((a,r)=>a+Number(r.amount),0),other:true});return top;}
function drawCategoryChart(canvas,rows){const ctx=canvas.getContext('2d'),w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio||1;canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.clearRect(0,0,w,h);const total=rows.reduce((a,r)=>a+Number(r.amount),0);if(!total){ctx.fillStyle=cssVar('--chart-label','#9aa2b2');ctx.font='12px '+cssVar('--font-ui','Inter');ctx.fillText('Sem despesas neste período',16,35);return;}const colors=CATEGORY_COLORS;let start=-Math.PI/2;const cx=w/2,cy=h/2,r=Math.min(w,h)*.34,inner=r*.58;groupCategories(rows).forEach((x,i)=>{const end=start+Number(x.amount)/total*Math.PI*2;ctx.beginPath();ctx.arc(cx,cy,r,start,end);ctx.arc(cx,cy,inner,end,start,true);ctx.closePath();ctx.fillStyle=x.other?'#6f7a8f':colors[i%colors.length];ctx.fill();start=end;});ctx.fillStyle=cssVar('--chart-center','#202a3e');ctx.textAlign='center';ctx.font='700 17px '+cssVar('--font-ui','Inter');ctx.fillText(money(total),cx,cy+3);ctx.font='9px '+cssVar('--font-ui','Inter');ctx.fillStyle=cssVar('--chart-label','#929bad');ctx.fillText('total no período',cx,cy+18);}
function drawTrendChart(canvas,rows){const ctx=canvas.getContext('2d'),w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio||1;canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.clearRect(0,0,w,h);const p={l:40,r:10,t:12,b:30},cw=w-p.l-p.r,ch=h-p.t-p.b,max=Math.max(100,...rows.flatMap(r=>[Number(r.income),Number(r.expense)]))*1.15;ctx.strokeStyle=cssVar('--chart-grid','#eef0f5');for(let i=0;i<4;i++){const y=p.t+ch*i/3;ctx.beginPath();ctx.moveTo(p.l,y);ctx.lineTo(w-p.r,y);ctx.stroke();}const step=cw/Math.max(1,rows.length),bw=Math.min(14,step*.27);rows.forEach((r,i)=>{const x=p.l+i*step+step/2;const a=Number(r.income),b=Number(r.expense);ctx.fillStyle=cssVar('--chart-income','#20aa80');ctx.fillRect(x-bw-1,p.t+ch-a/max*ch,bw,a/max*ch);ctx.fillStyle=cssVar('--chart-expense','#eda154');ctx.fillRect(x+1,p.t+ch-b/max*ch,bw,b/max*ch);ctx.fillStyle=cssVar('--chart-label','#929bad');ctx.font='9px '+cssVar('--font-ui','Inter');ctx.textAlign='center';ctx.fillText(MONTHS_SHORT[Number(r.period.slice(5,7))-1]||r.period.slice(5),x,h-9);});ctx.fillStyle=cssVar('--chart-label','#929bad');ctx.textAlign='left';ctx.font='8px '+cssVar('--font-ui','Inter');for(let i=0;i<3;i++){const v=max*(3-i)/3,y=p.t+ch*i/3;ctx.fillText(v>=1000?`${(v/1000).toLocaleString('pt-BR',{maximumFractionDigits:1})} mil`:Math.round(v).toLocaleString('pt-BR'),2,y+3);}canvas.title=rows.map(r=>`${monthLabel(r.period)}: receitas ${money(r.income)}, despesas ${money(r.expense)}`).join('\n');}
async function renderSettings(){
  const [s,ai,tg,me,methods]=await Promise.all([api('/settings'),api('/assistant/status'),api('/telegram/status'),api('/auth/me'),api('/payment-methods')]);
  paymentMethods=methods;
  currentUser=me;$('#user-chip').textContent=me.display_name;applyAppearance(s);
  $('#default-account').value=s.default_account_id||'';$('#default-payment-method').value=s.default_payment_method_id||'';defaultAccountId=s.default_account_id||null;defaultPaymentMethodId=s.default_payment_method_id||null;$('#ollama-model').textContent=ai.model+(ai.model_installed?' · instalado':' · não baixado');$('#ollama-status').textContent=!ai.enabled?'Desativado':ai.running?'Ollama ativo':'Ollama não está iniciado';$('#ollama-status').style.color=ai.enabled&&ai.running?'#188f6c':'#b77a45';
  const tgStatus=$('#telegram-status');const userStatus=$('#telegram-user-status');const detail=$('#telegram-detail');tgStatus.textContent=!tg.enabled?'Desativado · configure o token no servidor':tg.last_error?`Atenção · ${tg.last_error}`:tg.running?(tg.bot_username?`Conectado · @${tg.bot_username}`:'Conectado'):'Iniciando';tgStatus.style.color=tg.enabled&&tg.running&&!tg.last_error?'#188f6c':'#b77a45';userStatus.textContent=tg.user_linked?'Vinculado a esta conta':'Não vinculado';detail.textContent=tg.user_linked?'Seu Telegram está vinculado a este perfil. O bot usa seus próprios dados financeiros.':'Gere um código abaixo e envie /vincular CÓDIGO ao bot no Telegram.';
  $('#users-panel').classList.toggle('hidden',me.role!=='admin');
  $('#payment-method-list').innerHTML=paymentMethods.filter(m=>m.active).map(m=>`<div class="payment-method-row"><div class="payment-method-meta"><strong>${escapeHtml(m.name)}</strong><small>${m.is_default?'Usada automaticamente nos novos lançamentos':m.is_system?'Forma inclusa no Luca':'Forma personalizada'}</small></div><div class="payment-method-actions">${m.is_default?'<span class="default-method-tag">PADRÃO ATUAL</span>':`<button class="btn btn-light btn-small" data-set-default-payment-method="${m.id}">Definir padrão</button>`}${m.is_system?'':`<button class="icon-button danger-icon" data-archive-payment-method="${m.id}" title="Arquivar forma de pagamento" aria-label="Arquivar ${escapeHtml(m.name)}">×</button>`}</div></div>`).join('');
  if(me.role==='admin'){const users=await api('/auth/users');$('#users-list').innerHTML=users.map(u=>`<div class="user-row"><span><strong>${escapeHtml(u.display_name)}</strong><small>${escapeHtml(u.email)} · ${u.role==='admin'?'Administrador':'Usuário'}</small></span><span class="user-row-actions"><span class="tag">${u.active?'Ativo':'Inativo'}</span>${u.id===me.id?'':`<button class="btn btn-light btn-small" data-toggle-user="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name)}" data-user-active="${u.active?1:0}">${u.active?'Desativar':'Reativar'}</button>`}</span></div>`).join('');}
}


function addChat(text,who='luca'){const box=document.createElement('div');box.className=`chat-bubble ${who}`;if(who==='luca'){const name=document.createElement('strong');name.textContent='Luca';box.append(name);}const p=document.createElement('p');p.textContent=text;box.append(p);$('#chat-messages').append(box);$('#chat-messages').scrollTop=$('#chat-messages').scrollHeight;return box;}
function addPendingCard(parsed){
  const box=document.createElement('div');box.className='chat-bubble luca';
  const title=document.createElement('strong');title.textContent='Luca · confira antes de salvar';
  const p=document.createElement('p');
  const isTransfer=parsed.kind==='transfer';
  if(isTransfer){
    p.textContent=`Transferência de ${money(parsed.amount)}\n${parsed.description}\nOrigem: ${parsed.from_account_name}\nDestino: ${parsed.to_account_name}\nData: ${fmtDate(parsed.occurred_at)}`;
  }else{
    const type=parsed.kind==='income'?'Entrada / receita':'Despesa';
    const amountLabel=Number(parsed.installments_total||1)>1?(parsed.installment_amount_mode==='purchase_total'?'Total da compra':'Valor de cada parcela'):'Valor';
    const details=[type,`${amountLabel}: ${money(parsed.amount)} · ${parsed.description}`,`Conta: ${parsed.account_name}`,`Categoria: ${parsed.category}`,`Data: ${fmtDate(parsed.occurred_at)}`];
    if(parsed.installments_total>1&&parsed.installment_amount_mode==='purchase_total')details.push(`Parcelas: ${parsed.installments_total}x`);
    if(parsed.kind==='expense')details.push(`Pagamento: ${parsed.payment_method_display||paymentLabels[parsed.payment_method]||'Não informado'}`);
    if(parsed.installments_total>1&&parsed.installment_amount_mode!=='purchase_total')details.push(`Parcelas: ${parsed.installments_total}x`);
    if(parsed.category_learning){
      const learned=parsed.category_learning;
      if(learned.source==='preference')details.push('🧠 Categoria aprendida de uma correção sua anterior.');
      else if(learned.source==='history'){
        const count=Number(learned.sample_count)||0;
        details.push(`🧠 Sugestão baseada em ${count} ${count===1?'lançamento semelhante':'lançamentos semelhantes'} do seu histórico.`);
      }
    }
    p.textContent=details.join('\n');
  }
  const actions=document.createElement('div');actions.className='chat-actions';
  const yes=document.createElement('button');yes.className='confirm-chat';yes.textContent=isTransfer?'Confirmar transferência':'Confirmar lançamento';
  const no=document.createElement('button');no.className='cancel-chat';no.textContent='Cancelar';
  yes.onclick=async()=>{
    yes.disabled=true;
    try{
      let result;
      if(isTransfer){
        result=await api('/transfers',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({from_account_id:parsed.from_account_id,to_account_id:parsed.to_account_id,amount:parsed.amount,description:parsed.description,occurred_at:parsed.occurred_at})});
        addChat(`Transferência de ${money(result.amount)} registrada: ${result.from_account} → ${result.to_account}.`+(result.warning?`\n⚠️ ${result.warning}`:''));
      }else{
        result=await api('/transactions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({account_id:parsed.account_id,kind:parsed.kind,amount:parsed.amount,description:parsed.description,category:parsed.category,payment_method:parsed.payment_method||'other',payment_method_id:parsed.payment_method_id||null,occurred_at:parsed.occurred_at,installments_total:parsed.installments_total||1,installment_amount_mode:parsed.installment_amount_mode||'per_installment'})});
        addChat((result.message||`${parsed.kind==='income'?'Entrada':'Despesa'} registrada.`)+(result.budget_alert?`\n⚠️ ${result.budget_alert}`:''));
      }
      pendingAssistant=null;await refreshAll();
    }catch(e){addChat(`Não consegui salvar: ${e.message}`);yes.disabled=false;return;}
    box.remove();
  };
  no.onclick=()=>{box.remove();pendingAssistant=null;addChat('Tudo bem, não registrei nada.');};
  actions.append(yes,no);box.append(title,p,actions);$('#chat-messages').append(box);$('#chat-messages').scrollTop=$('#chat-messages').scrollHeight;
}
async function sendAssistant(text){
  if(!text.trim())return;
  addChat(text,'user');$('#assistant-input').value='';
  const lower=text.toLowerCase();
  try{
    if(/^(quanto|qual|quais|como|onde|meu saldo|minha conta|meus gastos|meu patrimônio|meu patrimonio)/i.test(lower)||lower.includes('quanto gastei')||lower.includes('somando minhas contas')){
      const res=await api('/assistant/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:text})});addChat(res.reply);return;
    }
    const parsed=await api('/assistant/parse',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})});
    if(!parsed.ready){
      const what=parsed.missing_fields.join(', ');
      if(parsed.kind==='transfer'){
        addChat(`Entendi como uma transferência de ${parsed.amount?money(parsed.amount):'um valor não identificado'}. Para registrar corretamente, preciso identificar: ${what}.\nExemplo: “Transferi R$ 500 da Nubank para a conta da mãe”.`);
      }else if(parsed.kind==='income'){
        addChat(`Entendi como uma entrada de dinheiro${parsed.amount?` de ${money(parsed.amount)}`:''}. Só falta identificar: ${what}.\nExemplo: “Depositei R$ 2.400 na conta da mãe” ou “Recebi R$ 4.500 de salário na Caixa”.`);
      }else{
        addChat(`Entendi como uma despesa${parsed.amount?` de ${money(parsed.amount)}`:''}. Só falta identificar: ${what}.\nExemplo: “Gastei R$ 45,90 no almoço no débito pela Nubank”.`);
      }
      return;
    }
    pendingAssistant=parsed;addPendingCard(parsed);
  }catch(e){addChat(`Ops, tive um problema: ${e.message}`);}
}
async function refreshAll(){await loadAccounts();if(selectedPage==='dashboard')await renderDashboard();else navigate(selectedPage);}

// Navigation and global actions
$('#navigation').addEventListener('click',e=>{const b=e.target.closest('[data-page]');if(b)navigate(b.dataset.page);});
// ---- 1.9.0: list selection, bulk actions and shortcuts -------------------------------------
$('#transactions-table').addEventListener('change',e=>{const box=e.target.closest('[data-tx-pick]');if(!box)return;if(box.checked)selectedTx.add(box.value);else selectedTx.delete(box.value);syncTxSelection();});
$('#tx-pick-all').addEventListener('change',e=>{$$('[data-tx-pick]').forEach(b=>{if(e.target.checked)selectedTx.add(b.value);else selectedTx.delete(b.value);});syncTxSelection();});
$('#tx-bulk-clear').addEventListener('click',()=>{selectedTx.clear();syncTxSelection();});
$('#tx-bulk-delete').addEventListener('click',()=>runBulk({action:'delete'},`Excluir ${plural(selectedTx.size,'lançamento selecionado','lançamentos selecionados')}? Em compras parceladas, só as parcelas marcadas são excluídas.`));
$('#tx-bulk-apply-category').addEventListener('click',()=>{const category=$('#tx-bulk-category').value;if(!category){showNotice('Escolha a nova categoria.','error');return;}runBulk({action:'update',category});});
$('#tx-bulk-apply-date').addEventListener('click',()=>{let iso;try{iso=dateInputToISO($('#tx-bulk-date').value,true);}catch(err){showNotice(err.message,'error');return;}runBulk({action:'update',occurred_on:iso},`Mudar a data de ${plural(selectedTx.size,'lançamento','lançamentos')} para ${isoDateToBR(iso)}?`);});
$('#tx-bulk').addEventListener('focusin',()=>{const sel=$('#tx-bulk-category');if(sel.options.length>1)return;const names=categories.length?categories.filter(c=>c.active!==false).map(c=>c.name):fallbackCategories;sel.insertAdjacentHTML('beforeend',names.map(n=>`<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join(''));});
$('#tx-filter').addEventListener('click',()=>{selectedTx.clear();});
$('#tx-month').addEventListener('change',()=>$('#tx-filter').click());
document.addEventListener('keydown',e=>{
  if(e.ctrlKey||e.metaKey||e.altKey)return;
  const typing=e.target.closest('input,textarea,select,[contenteditable="true"]');
  const modalOpen=$$('.modal-backdrop').some(m=>!m.classList.contains('hidden'));
  if(typing||modalOpen)return;
  if(e.key==='n'||e.key==='N'){e.preventDefault();openModal('transaction-modal');}
  else if(e.key==='/'){e.preventDefault();navigate('transactions');setTimeout(()=>$('#tx-search')?.focus(),50);}
});
document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches('.clickable-stat[data-go]')){e.preventDefault();navigate(e.target.dataset.go);}});
document.addEventListener('click',e=>{const target=e.target instanceof Element?e.target:null;if(!target)return;const go=target.closest('[data-go]');if(go)navigate(go.dataset.go);const investNew=target.closest('[data-invest-new]');if(investNew){setAccountFormMode(null);$('#account-modal-title').textContent=investNew.dataset.investNew==='investment'?'Novo investimento':'Nova economia';$('#account-type').value=investNew.dataset.investNew;openModal('account-modal');return;}const investTo=target.closest('[data-invest-transfer-to]');if(investTo){$('#transfer-from').value='';$('#transfer-to').value=String(investTo.dataset.investTransferTo);openModal('transfer-modal');return;}const investFrom=target.closest('[data-invest-transfer-from]');if(investFrom){$('#transfer-from').value=String(investFrom.dataset.investTransferFrom);$('#transfer-to').value='';openModal('transfer-modal');return;}const modal=target.closest('[data-modal]');if(modal){if(modal.dataset.modal==='account-modal')setAccountFormMode(null);if(modal.dataset.modal==='transaction-modal')prepareNewTransactionForm();if(modal.dataset.modal==='recurring-modal')prepareNewRecurringForm();if(modal.dataset.modal==='friend-entry-modal'){const f=$('#friend-entry-form');f.reset();f.editing_id.value='';f.person_name.readOnly=false;f.direction.disabled=false;f.elements.reminder_enabled.checked=false;$('#friend-entry-options').open=false;setTodayOnDateFields(f);$('#friend-entry-modal-title').textContent='Novo acerto';}openModal(modal.dataset.modal);}});

$$('.close-modal').forEach(b=>b.addEventListener('click',()=>closeModal(b)));
// Only close a modal when the pointer both starts and ends on the backdrop.
// Dragging text out of an input/date field must not dismiss the form.
$$('.modal-backdrop').forEach(backdrop=>{
  let pointerStartedOnBackdrop=false;
  backdrop.addEventListener('pointerdown',event=>{pointerStartedOnBackdrop=event.target===backdrop;});
  backdrop.addEventListener('pointerup',event=>{
    const shouldClose=pointerStartedOnBackdrop&&event.target===backdrop;
    pointerStartedOnBackdrop=false;
    if(shouldClose)backdrop.classList.add('hidden');
  });
  backdrop.addEventListener('pointercancel',()=>{pointerStartedOnBackdrop=false;});
});
setupMonthPickers();setupFilePickers();setupMoneyInputs();setupResponsiveTables();setupBrazilianDateInputs();$$('.date-br[data-default-today]').forEach(el=>{if(!el.value)el.value=isoDateToBR(todayISO());});$('#dash-month').value=monthNow();$('#tx-month').value=monthNow();$('#budget-month').value=monthNow();const yearNow=new Date().getFullYear();$('#tx-year').innerHTML=Array.from({length:yearNow-2000+1},(_,i)=>yearNow-i).map(y=>`<option value="${y}">${y}</option>`).join('');$('#tx-year').value=String(yearNow);$('#tx-period-mode').addEventListener('change',()=>{const mode=$('#tx-period-mode').value;$('#tx-month').classList.toggle('hidden',mode!=='month');$('#tx-year').classList.toggle('hidden',mode!=='year');$('#tx-range').classList.toggle('hidden',mode!=='range');});$('#tx-period-mode').value='month';$('#tx-period-mode').dispatchEvent(new Event('change'));$('#tx-start-date').value=isoDateToBR(`${yearNow}-01-01`);$('#tx-end-date').value=isoDateToBR(todayISO());$('#report-month').value=monthNow();$('#budget-form-month').value=monthNow();$('#today-label').textContent=new Date().toLocaleDateString('pt-BR',{weekday:'short',day:'2-digit',month:'short',year:'numeric'});
$('#tx-form-date').value=isoDateToBR(todayISO());$('#transfer-date').value=isoDateToBR(todayISO());$('#recurring-date').value=isoDateToBR(todayISO());
fillCategorySelect($('#tx-form-category'));fillCategorySelect($('#budget-category'));fillCategorySelect($('#recurring-category'));
$('#dash-month').addEventListener('change',renderDashboard);$('#tx-filter').addEventListener('click',()=>{transactionPage=1;renderTransactions();});$('#tx-search').addEventListener('keydown',e=>{if(e.key==='Enter'){transactionPage=1;renderTransactions();}});['#tx-kind','#tx-account','#tx-category-filter','#tx-payment-filter','#tx-period-mode','#tx-month','#tx-year'].forEach(selector=>$(selector).addEventListener('change',()=>{transactionPage=1;renderTransactions();}));$('#tx-start-date').addEventListener('change',()=>{transactionPage=1;});$('#tx-end-date').addEventListener('change',()=>{transactionPage=1;});$('#tx-page-size').addEventListener('change',()=>{transactionPageSize=Number($('#tx-page-size').value);transactionPage=1;renderTransactions();});$('#tx-page-prev').addEventListener('click',()=>{if(transactionPage>1){transactionPage--;renderTransactions();}});$('#tx-page-next').addEventListener('click',()=>{transactionPage++;renderTransactions();});$('#recurring-status-filter').addEventListener('change',renderRecurring);$('#budget-month').addEventListener('change',renderBudgets);$('#report-month').addEventListener('change',renderReports);$('#monthly-review-checks').addEventListener('change',async e=>{if(e.target.matches('[data-review-check]')){try{await saveMonthlyReview();}catch(err){showNotice(err.message,'error');}}});$('#monthly-review-save').addEventListener('click',async()=>{try{await saveMonthlyReview();showNotice('Fechamento mensal salvo.');}catch(err){showNotice(err.message,'error');}});




$('#account-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f),editingId=d.editing_id;['closing_day','due_day'].forEach(k=>d[k]=d[k]?Number(d[k]):null);try{if(editingId){await api(`/accounts/${editingId}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.assign({name:d.name,...(d.account_type?{account_type:d.account_type}:{}),initial_balance:String(d.initial_balance||'0'),credit_limit:String(d.credit_limit||'0'),closing_day:d.closing_day,due_day:d.due_day,default_payment_method_id:d.default_payment_method_id?Number(d.default_payment_method_id):null},(f.is_default.checked&&!f.is_default.disabled&&$('#account-is-default').dataset.original!=='1')||(!f.is_default.checked&&$('#account-is-default').dataset.original==='1')?{is_default:f.is_default.checked}:{}))});showNotice('Conta atualizada.');}else{['initial_balance','credit_limit'].forEach(k=>d[k]=d[k]||'0');d.default_payment_method_id=d.default_payment_method_id?Number(d.default_payment_method_id):null;d.is_default=f.is_default.checked;delete d.editing_id;await api('/accounts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});showNotice(d.account_type==='investment'?'Investimento cadastrado.':d.account_type==='savings'?'Economia cadastrada.':'Conta cadastrada com sucesso.');}setAccountFormMode(null);closeModal(f);await refreshAll();}catch(err){showNotice(err.message,'error');}});
$('#transaction-form').addEventListener('submit',async e=>{
  e.preventDefault();const f=e.currentTarget,d=formObject(f),editing=!!d.editing_id;
  d.account_id=Number(d.account_id);d.payment_method_id=Number(d.payment_method_id);
  d.installments_total=Number(d.installments_total||1);
  d.installment_amount_mode=f.dataset.editGroup==='true'?'per_installment':(d.installment_amount_mode||'purchase_total');
  d.is_opening_balance=f.is_opening_balance.checked;d.amount=String(d.amount);
  try{
    d.occurred_at=dateInputToISO(d.occurred_at);d.occurred_at=d.occurred_at?d.occurred_at+'T12:00:00':null;
    let r;
    if(editing){
      const id=d.editing_id;delete d.editing_id;
      if(f.dataset.editGroup==='true'){d.apply_to_installment_group=true;delete d.is_opening_balance;}
      else{delete d.installments_total;delete d.installment_amount_mode;d.apply_to_installment_group=false;}
      r=await api(`/transactions/${id}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});
    }else{
      delete d.editing_id;delete d.apply_to_installment_group;
      if(d.amount&&d.account_id){
        const similar=await api(`/transactions/similar?${new URLSearchParams({account_id:d.account_id,amount:d.amount,kind:d.kind||'expense',occurred_on:(d.occurred_at||todayISO()).slice(0,10)})}`).catch(()=>[]);
        if(similar.length&&!confirm(`Já existe um lançamento com o mesmo valor nesta conta, em data próxima:\n\n${similar.map(x=>`• ${x.description}: ${money(x.amount)} em ${fmtDate(x.date)}`).join('\n')}\n\nCadastrar mesmo assim?`))return;
      }
      r=await api('/transactions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});
    }
    f.reset();f.dataset.editGroup='false';$('#tx-form-date').value=isoDateToBR(todayISO());
    $('#tx-form-account').value=defaultAccountId?String(defaultAccountId):'';
    $('#tx-form-method').value=String(methodForAccount($('#tx-form-account').value)||'');
    $('#transaction-modal h2').textContent='Novo lançamento';$('#tx-edit-group-help').classList.add('hidden');$('#tx-duplicate-help')?.classList.add('hidden');
    closeModal(f);if(r.budget_alert)showNotice(`${r.message||'Lançamento registrado.'} ⚠️ ${r.budget_alert}`,'error');else showNotice(r.message||'Lançamento atualizado.');await refreshAll();updateInstallmentAmountHelp();
  }catch(err){showNotice(err.message,'error');}
});
$('#tx-form-installments').addEventListener('input',updateInstallmentAmountHelp);
$('#transaction-form [name="amount"]').addEventListener('input',updateInstallmentAmountHelp);
['installments_total','installment_amount_mode','kind','payment_method_id'].forEach(name=>$('#transaction-form').elements[name].addEventListener('change',updateInstallmentAmountHelp));
$('#tx-form-installments').addEventListener('input',updateInstallmentAmountHelp);
$('#transfer-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f);d.from_account_id=Number(d.from_account_id);d.to_account_id=Number(d.to_account_id);try{d.occurred_at=dateInputToISO(d.occurred_at);d.occurred_at=d.occurred_at?d.occurred_at+'T12:00:00':null;const tr=await api('/transfers',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});f.reset();$('#transfer-date').value=isoDateToBR(todayISO());closeModal(f);showNotice(tr.warning?'Transferência registrada. Atenção: '+tr.warning:'Transferência registrada sem alterar seus gastos do período.',tr.warning?'error':'success');await refreshAll();}catch(err){showNotice(err.message,'error');}});
$('#budget-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f);d.year=Number(d.period.slice(0,4));d.month=Number(d.period.slice(5,7));delete d.period;d.amount=String(d.amount).replace(',','.');try{await api('/budgets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});closeModal(f);showNotice('Limite salvo.');await renderBudgets();}catch(err){showNotice(err.message,'error');}});
$('#goal-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f);d.target_amount=String(d.target_amount).replace(',','.');d.current_amount=String(d.current_amount||'0').replace(',','.');try{d.target_date=dateInputToISO(d.target_date);await api('/goals',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});f.reset();closeModal(f);showNotice('Meta criada.');await renderGoals();}catch(err){showNotice(err.message,'error');}});
$('#goal-movement-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f),id=d.goal_id;d.amount=String(d.amount).replace(',','.');delete d.goal_id;try{await api(`/goals/${id}/movements`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});closeModal(f);showNotice('Meta atualizada.');await renderGoals();}catch(err){showNotice(err.message,'error');}});
$('#recurring-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f),editingId=d.editing_id;d.account_id=Number(d.account_id);d.payment_method_id=Number(d.payment_method_id);d.amount=String(d.amount).replace(',','.');delete d.editing_id;try{d.next_due_date=dateInputToISO(d.next_due_date,true);const saved=editingId?await api(`/recurring/${editingId}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)}):await api('/recurring',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});closeModal(f);f.reset();f.editing_id.value='';$('#recurring-modal h2').textContent='Nova recorrência';$('#recurring-date').value=isoDateToBR(todayISO());showNotice(saved.message||(editingId?'Recorrência atualizada.':'Recorrência cadastrada.'));await renderRecurring();}catch(err){showNotice(err.message,'error');}});

// Friend-to-friend receivables and payables.
$('#friend-entry-form').addEventListener('submit',async e=>{
  e.preventDefault();const f=e.currentTarget,d=formObject(f),editingId=d.editing_id;
  d.amount=String(d.amount).replace(',','.');d.reminder_enabled=f.elements.reminder_enabled.checked;
  try{d.due_date=dateInputToISO(d.due_date);d.remind_on=dateInputToISO(d.remind_on);
    if(editingId){const patch={description:d.description,amount:d.amount,due_date:d.due_date,remind_on:d.remind_on,reminder_enabled:d.reminder_enabled,notes:d.notes||null};await api(`/friends/entries/${editingId}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(patch)});showNotice('Registro atualizado.');}
    else{delete d.editing_id;await api('/friends/entries',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});showNotice('Registro entre amigos criado.');}
    f.reset();f.person_name.readOnly=false;f.direction.disabled=false;f.elements.reminder_enabled.checked=false;$('#friend-entry-options').open=false;setTodayOnDateFields(f);closeModal(f);await renderFriends();
  }catch(err){showNotice(err.message,'error');}
});
$('#friend-settlement-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f),id=d.entry_id;d.amount=String(d.amount).replace(',','.');d.create_transaction=f.elements.create_transaction.checked;d.account_id=d.create_transaction?Number(d.account_id):null;d.payment_method_id=d.create_transaction?Number(d.payment_method_id):null;delete d.entry_id;try{d.settled_at=dateInputToISO(d.settled_at,true);const result=await api(`/friends/entries/${id}/settlements`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});closeModal(f);const movement=result.created_transaction;const future=d.settled_at>todayISO();showNotice(!movement?'Acerto registrado sem criar outro lançamento bancário.':future?`Acerto agendado. O lançamento de ${money(movement.amount)} em ${movement.account_name} terá efeito no saldo em ${fmtDate(d.settled_at)}.`:`Acerto registrado. ${movement.kind==='income'?'Receita':'Despesa'} de ${money(movement.amount)} criada em ${movement.account_name}.`);await refreshAll();}catch(err){showNotice(err.message,'error');}});
$('#friend-entry-options').addEventListener('toggle',e=>{if(e.currentTarget.open){const f=$('#friend-entry-form');if(!f.due_date.value)f.due_date.value=isoDateToBR(todayISO());if(!f.remind_on.value)f.remind_on.value=isoDateToBR(todayISO());}});
$('#friend-filter').addEventListener('change',renderFriends);
$('#friend-person-filter').addEventListener('change',renderFriends);
$('#friend-print-report').addEventListener('click',()=>{
  if($('#friend-print-report').disabled)return;
  document.body.classList.add('print-friend-report');
  window.addEventListener('afterprint',()=>document.body.classList.remove('print-friend-report'),{once:true});
  window.print();
});
$('#enable-friend-notifications').addEventListener('click',async()=>{if(!('Notification' in window)){showNotice('Este navegador não oferece notificações de área de trabalho.','error');return;}const permission=await Notification.requestPermission();if(permission==='granted'){showNotice('Notificações ativadas. O Luca avisará quando houver lembretes pendentes.');await notifyFriendReminders();}else{showNotice('Permissão de notificações não concedida. Os lembretes continuam visíveis dentro do Luca.','error');}});
function updateFriendSettlementMovementFields(){const f=$('#friend-settlement-form'),enabled=f.elements.create_transaction.checked;const accountLabel=$('#friend-settlement-account-label'),methodLabel=$('#friend-settlement-method')?.closest('label');[accountLabel,methodLabel].forEach(label=>{if(label)label.classList.toggle('hidden',!enabled);});f.elements.account_id.disabled=!enabled;f.elements.account_id.required=enabled;f.elements.payment_method_id.disabled=!enabled;f.elements.payment_method_id.required=enabled;}
$('#friend-settlement-form').elements.create_transaction.addEventListener('change',updateFriendSettlementMovementFields);
$('#friend-settlement-date').value=isoDateToBR(todayISO());

// Table actions
 document.addEventListener('click',async e=>{
  const edit=e.target.closest('[data-edit-tx]');if(edit){
    try{
      const selected=await api(`/transactions/${edit.dataset.editTx}`);
      const f=$('#transaction-form');f.reset();f.dataset.editGroup='false';$('#tx-edit-group-help').classList.add('hidden');$('#tx-duplicate-help')?.classList.add('hidden');
      let t=selected, groupRows=[];
      if(selected.installment_group_id){
        groupRows=await api(`/transactions/${selected.id}/installments`);
        if(groupRows.length){t=groupRows[0];f.dataset.editGroup='true';$('#tx-edit-group-help').classList.remove('hidden');}
      }
      f.editing_id.value=t.id;f.kind.value=t.kind;f.amount.value=t.amount;
      f.description.value=String(t.description).replace(/\s+\(\d+\/\d+\)$/,'');
      // Archived categories, accounts or payment methods are not in the selects: show them so
      // the transaction keeps its value when other fields are edited.
      clearTemporaryOptions(f);
      ensureSelectOption(f.category,t.category,`${t.category} (arquivada)`);f.category.value=t.category;
      ensureSelectOption(f.account_id,t.account_id,`${t.account_name||'Conta'} (arquivada)`);f.account_id.value=t.account_id;
      ensureSelectOption(f.payment_method_id,t.payment_method_id,`${t.payment_method_display||'Forma'} (arquivada)`);
      f.payment_method_id.value=t.payment_method_id||paymentMethodIdForCode(t.payment_method)||'';
      f.installments_total.value=groupRows.length?Number(t.installments_total||groupRows.length):1;
      f.installments_total.readOnly=Boolean(groupRows.length);
      f.installment_amount_mode.value='per_installment';
      f.is_opening_balance.checked=!!t.is_opening_balance;$('#tx-advanced-details').open=Boolean(groupRows.length||t.is_opening_balance);
      f.occurred_at.value=isoDateToBR((t.occurred_at||'').slice(0,10));f.notes.value=t.notes||'';
      $('#transaction-modal h2').textContent=groupRows.length?'Editar compra parcelada':'Editar lançamento';
      updateInstallmentAmountHelp();openModal('transaction-modal');
    }catch(err){showNotice(err.message,'error');}
  }
  const duplicate=e.target.closest('[data-duplicate-tx]');if(duplicate){try{await openTransactionDuplicate(duplicate.dataset.duplicateTx);}catch(err){showNotice(err.message,'error');}}
  const del=e.target.closest('[data-delete-tx]');if(del&&del.dataset.group){const f=$('#installment-delete-form');f.reset();f.transaction_id.value=del.dataset.deleteTx;f.cancel_from.value=isoDateToBR(todayISO());openModal('installment-delete-modal');return;}if(del){const grouped=!!del.dataset.group;const message=grouped?'Esta compra tem parcelas futuras. Excluir todas as parcelas desta compra?':'Excluir este lançamento?';if(confirm(message)){try{await api(`/transactions/${del.dataset.deleteTx}${grouped?'?delete_installment_group=true':''}`,{method:'DELETE'});showNotice(grouped?'Compra parcelada excluída.':'Lançamento excluído.');await refreshAll();}catch(err){showNotice(err.message,'error');}}}
  const viewTx=e.target.closest('[data-view-account-transactions]');if(viewTx){
    ['#tx-search','#tx-kind','#tx-category-filter','#tx-payment-filter'].forEach(sel=>{$(sel).value='';});
    $('#tx-account').value=viewTx.dataset.viewAccountTransactions;$('#tx-period-mode').value='all';$('#tx-period-mode').dispatchEvent(new Event('change'));
    transactionPage=1;navigate('transactions');return;
  }
  const cardConfig=e.target.closest('[data-edit-card-settings]');if(cardConfig){const item=allAccountsCache.find(a=>Number(a.id)===Number(cardConfig.dataset.editCardSettings))||accounts.find(a=>Number(a.id)===Number(cardConfig.dataset.editCardSettings));if(item){setAccountFormMode(item);openModal('account-modal');}}
  const openStatement=e.target.closest('[data-open-statement]');if(openStatement){$('#statement-modal').dataset.cardId=openStatement.dataset.openStatement;const summary=await api('/summary');const currentClose=summary.credit_statement_overview?.current_closing_date;$('#statement-month').value=currentClose?currentClose.slice(0,7):monthNow();$('#statement-reconciliation-result').innerHTML='';$('#statement-reconciliation-form').reset();openModal('statement-modal');await loadStatement();}
  const reconcileAdd=e.target.closest('[data-recon-add]');if(reconcileAdd){prepareNewTransactionForm();const f=$('#transaction-form');f.kind.value=reconcileAdd.dataset.kind;f.amount.value=String(reconcileAdd.dataset.amount);f.description.value=reconcileAdd.dataset.title;f.account_id.value=$('#statement-modal').dataset.cardId;f.elements.payment_method_id.value=paymentMethodIdForCode('credit')||'';f.category.value=categories.find(c=>c.name.toLowerCase()==='outros')?.name||f.category.value;f.occurred_at.value=isoDateToBR(reconcileAdd.dataset.date);updateInstallmentAmountHelp();closeModal($('#statement-modal'));openModal('transaction-modal');}
  const archive=e.target.closest('[data-archive-account]');if(archive&&confirm('Arquivar esta conta? O histórico será preservado.')){try{await api(`/accounts/${archive.dataset.archiveAccount}`,{method:'DELETE'});showNotice('Conta arquivada. Ela ficará disponível na seção Contas arquivadas.');await refreshAll();}catch(err){showNotice(err.message,'error');}}
  const restoreAccount=e.target.closest('[data-restore-account]');if(restoreAccount){try{await api(`/accounts/${restoreAccount.dataset.restoreAccount}/restore`,{method:'POST'});showNotice('Conta restaurada e disponível novamente nos lançamentos.');await refreshAll();}catch(err){showNotice(err.message,'error');}}
  const permanentDelete=e.target.closest('[data-permanent-delete-account]');if(permanentDelete&&!permanentDelete.disabled&&confirm('Excluir esta conta definitivamente? Esta ação não pode ser desfeita.')){try{await api(`/accounts/${permanentDelete.dataset.permanentDeleteAccount}/permanent`,{method:'DELETE'});showNotice('Conta excluída permanentemente.');await refreshAll();}catch(err){showNotice(err.message,'error');}}
  const db=e.target.closest('[data-delete-budget]');if(db&&confirm('Remover este limite mensal?')){try{await api(`/budgets/${db.dataset.deleteBudget}`,{method:'DELETE'});await renderBudgets();showNotice('Limite removido.');}catch(err){showNotice(err.message,'error');}}
  const delMovement=e.target.closest('[data-delete-movement]');if(delMovement){const isTransfer=delMovement.dataset.deleteMovement==='transfer';if(!confirm(isTransfer?'Excluir esta transferência? Os saldos das duas contas voltam ao que eram antes dela.':'Excluir este pagamento de fatura? A dívida do cartão e o saldo da conta que pagou voltam ao que eram antes.'))return;try{const r=await api(`/${isTransfer?'transfers':'credit-payments'}/${delMovement.dataset.movementId}`,{method:'DELETE'});showNotice(r.message);await refreshAll();}catch(err){showNotice(err.message,'error');}return;}
  const archiveGoal=e.target.closest('[data-archive-goal]');if(archiveGoal&&confirm(`Arquivar a meta “${archiveGoal.dataset.goalName}”? Ela deixa de aparecer na lista; nenhum saldo de conta é alterado.`)){try{await api(`/goals/${archiveGoal.dataset.archiveGoal}`,{method:'DELETE'});await renderGoals();showNotice('Meta arquivada.');}catch(err){showNotice(err.message,'error');}return;}
  const goal=e.target.closest('[data-goal-move]');if(goal){$('#goal-movement-title').textContent=`Atualizar: ${goal.dataset.goalName}`;$('#goal-movement-form [name=goal_id]').value=goal.dataset.goalMove;openModal('goal-movement-modal');}
  const settle=e.target.closest('[data-friend-settle]');if(settle){const usable=accounts.filter(a=>a.active&&a.account_type!=='credit_card');const f=$('#friend-settlement-form');f.reset();if(!usable.length)f.elements.create_transaction.checked=false;updateFriendSettlementMovementFields();fillSelect($('#friend-settlement-account'),usable,'Selecione uma conta');fillFriendSettlementPaymentMethods();f.entry_id.value=settle.dataset.friendSettle;f.amount.value=settle.dataset.friendRemaining;f.settled_at.value=isoDateToBR(todayISO());f.account_id.value=String(defaultAccountId||usable[0]?.id||'');if(!f.payment_method_id.value&&paymentMethods.length)fillFriendSettlementPaymentMethods();const receivable=settle.dataset.friendDirection==='receivable';$('#friend-settlement-title').textContent=receivable?'Registrar recebimento':'Registrar pagamento';$('#friend-settlement-caption').textContent=`${settle.dataset.friendPerson} · saldo pendente ${money(settle.dataset.friendRemaining)}`;$('#friend-settlement-account-label').firstChild.textContent=receivable?'Conta que recebeu':'Conta de onde saiu';const submit=f.querySelector('button[type="submit"]');submit.textContent=receivable?'Registrar recebimento':'Registrar pagamento';openModal('friend-settlement-modal');}
  const undoSettlement=e.target.closest('[data-friend-settlement-undo]');if(undoSettlement){const entryId=Number(undoSettlement.dataset.friendEntry),settlementId=Number(undoSettlement.dataset.friendSettlementUndo),person=undoSettlement.dataset.friendPerson||'';if(!confirm('Desfazer esta baixa? O valor voltará ao saldo pendente e a movimentação bancária vinculada será removida do saldo.'))return;try{const result=await api(`/friends/entries/${entryId}/settlements/${settlementId}`,{method:'DELETE'});showNotice(result.deleted_transaction?'Baixa desfeita e lançamento bancário removido.':'Baixa desfeita. Nenhum lançamento bancário estava vinculado.');await refreshAll();await showFriendHistory(entryId,person);}catch(err){showNotice(err.message,'error');}}
  const history=e.target.closest('[data-friend-history]');if(history){try{await showFriendHistory(Number(history.dataset.friendHistory),history.dataset.friendHistoryPerson);}catch(err){showNotice(err.message,'error');}}
  const editFriend=e.target.closest('[data-friend-edit]');if(editFriend){try{await openFriendEdit(Number(editFriend.dataset.friendEdit));}catch(err){showNotice(err.message,'error');}}
  const deleteFriend=e.target.closest('[data-friend-delete]');if(deleteFriend&&confirm('Excluir este registro? Essa ação não pode ser desfeita.')){try{await api(`/friends/entries/${deleteFriend.dataset.friendDelete}`,{method:'DELETE'});showNotice('Registro removido.');await renderFriends();}catch(err){showNotice(err.message,'error');}}
  const reminderDone=e.target.closest('[data-reminder-done]');if(reminderDone){try{await api(`/friends/entries/${reminderDone.dataset.reminderDone}/reminder/acknowledge`,{method:'POST'});await renderFriendReminderBanner();await renderFriendReminderBanner('#dashboard-friend-reminders');showNotice('Lembrete dispensado por hoje.');}catch(err){showNotice(err.message,'error');}}
  const editRecurring=e.target.closest('[data-edit-recurring]');if(editRecurring){try{await openRecurringEdit(Number(editRecurring.dataset.editRecurring));}catch(err){showNotice(err.message,'error');}}
  const toggleRecurring=e.target.closest('[data-toggle-recurring]');if(toggleRecurring){const active=toggleRecurring.dataset.active==='true';const nextDue=toggleRecurring.dataset.nextDue||'';if(!active&&nextDue&&nextDue<todayISO()&&!confirm(`A próxima ocorrência está vencida desde ${fmtDate(nextDue)}. Ao reativar, o Luca poderá recuperar as ocorrências atrasadas e gerar mais de um lançamento. Deseja continuar?`))return;try{await api(`/recurring/${toggleRecurring.dataset.toggleRecurring}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({active:!active})});await renderRecurring();showNotice(active?'Recorrência pausada. Ela não gerará novos lançamentos.':'Recorrência reativada.');}catch(err){showNotice(err.message,'error');}}
  const selectFriend=e.target.closest('[data-select-friend]');if(selectFriend){$('#friend-person-filter').value=selectFriend.dataset.selectFriend;await renderFriends();$('#friend-person-report').scrollIntoView({behavior:'smooth',block:'nearest'});}
 });
// Previous / next statement: shift the closing month and reuse the month field's change handler.
function shiftStatementMonth(delta){const input=$('#statement-month'),[y,m]=(input.value||monthNow()).split('-').map(Number),d=new Date(y,m-1+delta,1);input.value=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`;input.dispatchEvent(new Event('change'));}
$('#statement-prev')?.addEventListener('click',()=>shiftStatementMonth(-1));
$('#statement-next')?.addEventListener('click',()=>shiftStatementMonth(1));
$('#statement-month').addEventListener('change',()=>{$('#statement-reconciliation-result').innerHTML='';$('#statement-reconciliation-form').reset();loadStatement();});
$('#generate-recurring').addEventListener('click',async()=>{if(!confirm('Gerar todos os lançamentos recorrentes vencidos até hoje?'))return;try{const r=await api('/recurring/generate',{method:'POST'});showNotice(r.generated?`${plural(r.generated,'lançamento gerado','lançamentos gerados')}.`:'Nenhuma recorrência vencida para gerar.');await renderRecurring();await refreshAll();}catch(e){showNotice(e.message,'error');}});

// Assistant: natural language and optional voice capture
$('#assistant-form').addEventListener('submit',e=>{e.preventDefault();sendAssistant($('#assistant-input').value);});$$('[data-prompt]').forEach(b=>b.addEventListener('click',()=>sendAssistant(b.dataset.prompt)));
$('#record-audio').addEventListener('click',async()=>{
  if(mediaRecorder&&mediaRecorder.state==='recording'){mediaRecorder.stop();$('#record-audio').textContent='🎙';return;}
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){showNotice('Seu navegador não oferece gravação de áudio. Use Chrome ou Edge atualizado.','error');return;}
  try{const stream=await navigator.mediaDevices.getUserMedia({audio:true});recordedChunks=[];mediaRecorder=new MediaRecorder(stream);mediaRecorder.ondataavailable=e=>{if(e.data.size)recordedChunks.push(e.data);};mediaRecorder.onstop=async()=>{stream.getTracks().forEach(t=>t.stop());const blob=new Blob(recordedChunks,{type:mediaRecorder.mimeType||'audio/webm'});const ext=blob.type.includes('mp4')?'.mp4':'.webm';const file=new File([blob],`luca-audio${ext}`,{type:blob.type});const data=new FormData();data.append('file',file);addChat('🎙 Áudio enviado para transcrição...','user');try{const r=await api('/assistant/transcribe',{method:'POST',body:data});addChat(`Entendi o áudio como: “${r.text}”`);await sendAssistant(r.text);}catch(err){addChat(`Não consegui transcrever: ${err.message}`);}};mediaRecorder.start();$('#record-audio').textContent='■';showNotice('Gravação iniciada. Clique novamente para finalizar.');}catch(err){showNotice('Permita o acesso ao microfone para gravar.','error');}
});


$('#save-settings').addEventListener('click',async()=>{const id=$('#default-account').value||null,methodId=$('#default-payment-method').value||null;if(!methodId){showNotice('Selecione uma forma de pagamento padrão.','error');return;}try{const saved=await api('/settings',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({default_account_id:id?Number(id):null,default_payment_method_id:Number(methodId)})});defaultAccountId=saved.default_account_id||null;defaultPaymentMethodId=saved.default_payment_method_id||null;await loadAccounts();await renderSettings();showNotice('Padrões atualizados. Os próximos lançamentos usarão essas opções.');}catch(e){showNotice(e.message,'error');}});
['#appearance-font','#appearance-scale','#appearance-density'].forEach(sel=>$(sel)?.addEventListener('change',updateAppearancePreview));
$('#save-appearance').addEventListener('click',async()=>{const prefs={font_family:$('#appearance-font').value,font_scale:$('#appearance-scale').value,density:$('#appearance-density').value};try{const saved=await api('/settings',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(prefs)});applyAppearance(saved);showNotice('Aparência salva neste perfil.');}catch(e){showNotice(e.message,'error');}});
$('#backup-db').addEventListener('click',()=>{window.location.href='/backup';});
$('#import-csv').addEventListener('click',async()=>{const file=$('#import-csv-file').files[0],accountId=$('#import-csv-account').value;if(!file||!accountId){showNotice('Selecione um arquivo CSV e uma conta para importar.','error');return;}const data=new FormData();data.append('file',file);try{const r=await api(`/import/transactions-csv?account_id=${accountId}`,{method:'POST',body:data});showNotice(r.message||`${plural(r.imported,'lançamento importado','lançamentos importados')} para ${r.account}.`);$('#import-csv-file').value='';await refreshAll();}catch(e){showNotice(e.message,'error');}});
$('#export-csv').addEventListener('click',()=>{const period=$('#report-month').value||monthNow();window.location.href=`/export/transactions.csv?year=${period.slice(0,4)}&month=${Number(period.slice(5,7))}`;});
$('#export-filtered-csv').addEventListener('click',()=>{try{const params=transactionFilterParams();window.location.href='/export/transactions.csv'+(params.toString()?'?'+params.toString():'');}catch(err){showNotice(err.message,'error');}});


$('#credit-payment-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f);d.credit_account_id=Number(d.credit_account_id);d.from_account_id=Number(d.from_account_id);d.amount=String(d.amount).replace(',','.');try{d.occurred_at=dateInputToISO(d.occurred_at);await api('/credit-payments',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});f.reset();setTodayOnDateFields(f);closeModal(f);showNotice('Pagamento da fatura registrado sem duplicar a despesa.');await refreshAll();}catch(err){showNotice(err.message,'error');}});
$('#add-category').addEventListener('click',async()=>{const input=$('#category-name'),name=input.value.trim();if(name.length<2){showNotice('Informe um nome com pelo menos 2 caracteres.','error');return;}try{await api('/categories',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});input.value='';categories=await api('/categories');fillCategorySelect($('#tx-form-category'));fillCategorySelect($('#budget-category'));fillCategorySelect($('#recurring-category'));fillCategoryFilter();await renderCategories();showNotice('Categoria cadastrada.');}catch(err){showNotice(err.message,'error');}});
document.addEventListener('click',async e=>{const target=e.target instanceof Element?e.target:null;if(!target)return;const archive=target.closest('[data-archive-category]');const restore=target.closest('[data-restore-category]');try{if(archive){await api(`/categories/${archive.dataset.archiveCategory}`,{method:'DELETE'});showNotice('Categoria arquivada. O histórico foi preservado.');await renderCategories();}else if(restore){await api(`/categories/${restore.dataset.restoreCategory}/restore`,{method:'POST'});showNotice('Categoria reativada.');await renderCategories();}}catch(err){showNotice(err.message,'error');}});
document.addEventListener('click',async e=>{const setDefault=e.target.closest('[data-set-default-payment-method]');if(setDefault){try{const saved=await api('/settings',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({default_payment_method_id:Number(setDefault.dataset.setDefaultPaymentMethod)})});defaultPaymentMethodId=saved.default_payment_method_id;await loadAccounts();await renderSettings();showNotice('Forma de pagamento padrão atualizada.');}catch(err){showNotice(err.message,'error');}}});
$('#add-payment-method').addEventListener('click',async()=>{const input=$('#payment-method-name'),name=input.value.trim();if(!name){showNotice('Informe o nome da forma de pagamento.','error');return;}try{await api('/payment-methods',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});input.value='';paymentMethods=await api('/payment-methods');if(!paymentMethods.some(m=>String(m.id)===String(defaultPaymentMethodId)&&m.active)){defaultPaymentMethodId=null;}fillPaymentMethodSelect($('#tx-form-method'));fillPaymentMethodSelect($('#recurring-method'));fillPaymentMethodSelect($('#default-payment-method'));fillPaymentMethodFilter();await renderSettings();showNotice('Forma de pagamento cadastrada.');}catch(e){showNotice(e.message,'error');}});
$('#create-user-invite').addEventListener('click',async()=>{try{const r=await api('/auth/invites',{method:'POST'});$('#invite-result').classList.remove('hidden');$('#invite-result').innerHTML=`<strong>Convite válido até ${fmtDate(r.expires_at)}</strong><code>${escapeHtml(r.invite_code)}</code><button class="btn btn-light" id="copy-invite">Copiar código</button>`;$('#copy-invite').addEventListener('click',()=>navigator.clipboard.writeText(r.invite_code).then(()=>showNotice('Convite copiado.')));showNotice('Convite criado. Compartilhe somente com a pessoa desejada.');}catch(e){showNotice(e.message,'error');}});
$('#create-telegram-link').addEventListener('click',async()=>{try{const r=await api('/telegram/link-code',{method:'POST'});$('#telegram-link-result').classList.remove('hidden');$('#telegram-link-result').innerHTML=`<strong>Código válido por 10 minutos</strong><code>${escapeHtml(r.command)}</code><button class="btn btn-light" id="copy-telegram-link">Copiar comando</button>`;$('#copy-telegram-link').addEventListener('click',()=>navigator.clipboard.writeText(r.command).then(()=>showNotice('Comando copiado.')));}catch(e){showNotice(e.message,'error');}});
$('#password-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget,d=formObject(f);if(d.new_password!==d.confirm_password){showNotice('A confirmação não confere com a nova senha.','error');return;}try{const r=await api('/auth/password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({current_password:d.current_password,new_password:d.new_password})});f.reset();showNotice(r.message);}catch(err){showNotice(err.message,'error');}});
$('#users-list').addEventListener('click',async e=>{const b=e.target.closest('[data-toggle-user]');if(!b)return;const active=b.dataset.userActive==='1';if(active&&!confirm(`Desativar o acesso de ${b.dataset.userName}? Os dados financeiros dessa pessoa são preservados e o acesso pode ser reativado depois.`))return;try{const r=await api(`/auth/users/${encodeURIComponent(b.dataset.toggleUser)}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({active:!active})});await renderSettings();showNotice(r.message);}catch(err){showNotice(err.message,'error');}});
$('#copy-budgets').addEventListener('click',async()=>{const period=$('#budget-month').value||monthNow();try{const r=await api('/budgets/copy',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({year:Number(period.slice(0,4)),month:Number(period.slice(5,7))})});await renderBudgets();showNotice(r.message,r.copied?'success':'error');}catch(err){showNotice(err.message,'error');}});
$('#agenda-toggle').addEventListener('click',()=>{agendaExpanded=!agendaExpanded;renderAgendaList();});
['#tx-form-kind','#tx-form-method'].forEach(sel=>$(sel).addEventListener('change',updateCreditIncomeHelp));
// Choosing an account in a new entry switches to that account's payment method.
[['#tx-form-account','#tx-form-method','#transaction-form'],['#recurring-account','#recurring-method','#recurring-form']].forEach(([accountSel,methodSel,formSel])=>$(accountSel)?.addEventListener('change',()=>{
  const form=$(formSel),method=$(methodSel);if(!form||!method||form.elements.editing_id?.value)return;
  const id=methodForAccount($(accountSel).value);if(id&&[...method.options].some(o=>o.value===String(id))){method.value=String(id);method.dispatchEvent(new Event('change'));}
}));
// Cancelled installment purchase: drop installments from a date on, or delete everything.
$('#installment-delete-form').addEventListener('submit',async e=>{e.preventDefault();const f=e.currentTarget;try{const r=await api(`/transactions/${f.transaction_id.value}/cancel-installments`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({cancel_from:dateInputToISO(f.cancel_from.value,true)})});closeModal(f);showNotice(r.message);await refreshAll();}catch(err){showNotice(err.message,'error');}});
$('#installment-delete-all').addEventListener('click',async()=>{const f=$('#installment-delete-form');if(!confirm('Excluir todas as parcelas desta compra, inclusive as já cobradas?'))return;try{await api(`/transactions/${f.transaction_id.value}?delete_installment_group=true`,{method:'DELETE'});closeModal(f);showNotice('Compra parcelada excluída.');await refreshAll();}catch(err){showNotice(err.message,'error');}});
$('#logout-button').addEventListener('click',async()=>{try{await fetch('/auth/logout',{method:'POST'});}finally{location.replace('/');}});
document.addEventListener('click',async e=>{const archive=e.target.closest('[data-archive-payment-method]');if(archive&&confirm('Arquivar esta forma de pagamento? O histórico será preservado.')){try{await api(`/payment-methods/${archive.dataset.archivePaymentMethod}`,{method:'DELETE'});paymentMethods=await api('/payment-methods');if(!paymentMethods.some(m=>String(m.id)===String(defaultPaymentMethodId)&&m.active)){defaultPaymentMethodId=null;}fillPaymentMethodSelect($('#tx-form-method'));fillPaymentMethodSelect($('#recurring-method'));fillPaymentMethodSelect($('#default-payment-method'));fillPaymentMethodFilter();await renderSettings();showNotice('Forma de pagamento arquivada.');}catch(err){showNotice(err.message,'error');}}});

// Inicializa o tema antes de carregar os dados para evitar flash de tema claro.
initTheme();

// Initial hydration
(async()=>{try{currentUser=await api('/auth/me');$('#user-chip').textContent=currentUser.display_name;await loadAccounts();navigate('dashboard');}catch(e){showNotice(`Não consegui carregar o Luca: ${e.message}`,'error');}})();
window.addEventListener('resize',()=>{if(selectedPage==='dashboard')renderDashboard();if(selectedPage==='reports')renderReports();});
setInterval(()=>{renderFriendReminderBanner('#dashboard-friend-reminders').catch(()=>{});notifyFriendReminders();},30*60*1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){renderFriendReminderBanner('#dashboard-friend-reminders').catch(()=>{});notifyFriendReminders();}});
