const $ = s => document.querySelector(s);
let products = [], sessionId = null, category = '全部';
const selected = new Set();
const messages = $('#messages');
function specText(product, field) {
  const raw = product[field];
  const value = Array.isArray(raw) ? raw.join('、') : raw;
  return value ? value + (product.simulated_fields?.includes(field) ? '（演示）' : '') : '未收录';
}
function priceText(product) {
  return product.demo_live_price == null
    ? `历史参考 ¥${product.price}`
    : `本场模拟 ¥${product.demo_live_price} · 历史参考 ¥${product.price}`;
}
function bubble(text, role='ai') { const el=document.createElement('div'); el.className=`bubble ${role}`; el.textContent=text; messages.append(el); messages.scrollTop=messages.scrollHeight; }
function renderCatalog() {
  const list = category === '全部' ? products : products.filter(p => p.category === category);
  $('#products').replaceChildren(...list.map(p => {
    const card = document.createElement('article');
    card.className = 'product';
    card.id = `product-${p.id}`;

    const art = document.createElement('div');
    art.className = 'product-art';
    art.textContent = ({裤装: '♧', 外套: '✳', 上衣: '✦', 裙装: '❋'})[p.category];
    const body = document.createElement('div');
    body.className = 'product-body';
    const label = document.createElement('small');
    label.textContent = `${p.number}号 · ${p.category}${p.stock <= 0 || !p.on_sale ? ' · 演示缺货' : ''}`;
    const name = document.createElement('b');
    name.textContent = p.name;
    name.title = p.name;
    const price = document.createElement('span');
    price.textContent = priceText(p);

    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = '商品资料';
    const description = document.createElement('p');
    description.textContent = p.description;
    details.append(summary, description);
    if (p.material || p.colors.length || p.sizes.length) {
      const facts = document.createElement('p');
      facts.textContent = ['material', 'colors', 'sizes'].map(field => specText(p, field)).join(' · ');
      details.append(facts);
    }
    for (const [url, text] of [[p.source_url, '商品与价格来源 ↗'], [p.detail_source_url, '品牌规格资料 ↗']]) {
      if (!url) continue;
      const source = document.createElement('a');
      source.href = url;
      source.target = '_blank';
      source.rel = 'noopener noreferrer';
      source.textContent = text;
      details.append(source);
    }
    body.append(label, name, price, details);
    card.append(art, body);
    return card;
  }));
}
function locate(id) {const p=products.find(x=>x.id===id);if(!p)return;category=p.category;document.querySelectorAll('.filters button').forEach(b=>b.classList.toggle('active',b.dataset.category===category));renderCatalog();const el=document.getElementById(`product-${id}`);el?.scrollIntoView({behavior:'smooth',block:'center'});el?.classList.add('highlight');setTimeout(()=>el?.classList.remove('highlight'),3500);}
function resultCard(p) {
  const el = document.createElement('div');
  el.className = 'result';
  const row = document.createElement('div');
  row.className = 'row';
  const title = document.createElement('strong');
  title.textContent = p.name;
  const number = document.createElement('span');
  number.className = 'num';
  number.textContent = `${p.number}号`;
  row.append(title, number);

  const reason = document.createElement('p');
  reason.textContent = p.reason + (p.match_uses_demo_specs ? ' 颜色或尺码按演示规格匹配。' : '');
  if (p.reason_source_url) {
    const source = document.createElement('a');
    source.href = p.reason_source_url;
    source.target = '_blank';
    source.rel = 'noopener noreferrer';
    source.textContent = '查看依据 ↗';
    reason.append(' ', source);
  }

  const foot = document.createElement('div');
  foot.className = 'row';
  const price = document.createElement('span');
  price.className = 'price';
  price.textContent = priceText(p);
  const actions = document.createElement('div');
  const select = document.createElement('button');
  select.textContent = selected.has(p.id) ? '取消对比' : '加入对比';
  select.onclick = () => {
    if (selected.has(p.id)) selected.delete(p.id);
    else if (selected.size < 3) selected.add(p.id);
    else {
      bubble('最多比较 3 件商品。');
      return;
    }
    select.textContent = selected.has(p.id) ? '取消对比' : '加入对比';
    $('#compare-button').textContent = `对比已选商品 (${selected.size})`;
  };
  const locateButton = document.createElement('button');
  locateButton.textContent = '定位商品 ↗';
  locateButton.onclick = () => locate(p.id);
  actions.append(select, locateButton);
  foot.append(price, actions);
  el.append(row, reason, foot);
  messages.append(el);
}
async function ask(query) {bubble(query,'user');$('#query').value='';const button=$('#chat-form button');button.disabled=true;button.textContent='查找中…';try{const res=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query,session_id:sessionId})});const data=await res.json();if(!res.ok)throw Error(data.error||'请求失败');sessionId=data.session_id;bubble(data.reply);data.products.forEach(resultCard);}catch(e){bubble(`暂时无法查找：${e.message}`)}finally{button.disabled=false;button.textContent='发送 ↗';messages.scrollTop=messages.scrollHeight;}}
fetch('/api/products').then(r=>r.json()).then(data=>{products=data.products;$('#count').textContent=products.length;$('#stage-count').textContent=products.length;renderCatalog()}).catch(()=>bubble('商品列表加载失败，请刷新页面。'));
$('#chat-form').addEventListener('submit',e=>{e.preventDefault();const q=$('#query').value.trim();if(q)ask(q)});
document.querySelectorAll('.chips button[data-query]').forEach(b=>b.addEventListener('click',()=>ask(b.dataset.query)));
$('#compare-button').addEventListener('click', async () => {
  if (selected.size < 2) {
    bubble('请先在推荐结果中选择至少 2 件商品。');
    return;
  }
  try {
    const res = await fetch('/api/compare', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ids: [...selected]})
    });
    if (!res.ok) throw Error('对比失败');
    const data = await res.json();
    bubble(data.reply);
    data.products.forEach(p => bubble(`${p.number}号 ${p.name}｜${priceText(p)}｜材质：${specText(p, 'material')}｜颜色：${specText(p, 'colors')}｜尺码：${specText(p, 'sizes')}`));
  } catch (e) {
    bubble('暂时无法比较商品。');
  }
});
document.querySelectorAll('.filters button').forEach(b=>b.addEventListener('click',()=>{category=b.dataset.category;document.querySelectorAll('.filters button').forEach(x=>x.classList.toggle('active',x===b));renderCatalog()}));
$('#toggle').addEventListener('click',()=>$('#catalog').scrollIntoView({behavior:'smooth'}));
