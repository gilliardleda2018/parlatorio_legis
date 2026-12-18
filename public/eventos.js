// SPDX-License-Identifier: AGPL-3.0-only
/* Eventos sem JavaScript inline: a política de segurança (CSP) não aceita onclick="…" nem <script> sem nonce, então um
   HTML injetado por engano não roda nada. Este arquivo carrega antes dos outros em todas as telas.

   - HTML montado em template:  `<button ${on('click', (ev, el) => A('proximo'))}>`  vira data-on-click="h1f"
   - HTML fixo da página:        <button data-on-click="UI:nome">  chama window.UI.nome(ev, el), definido na própria página
   Os handlers rodam como os inline: do elemento mais interno para fora, com this = elemento, e param se um deles
   chamar ev.stopPropagation(). Em submit o envio padrão é sempre cancelado (todas as telas tratam o envio por fetch). */
(() => {
  const TIPOS = ['click', 'input', 'change', 'submit', 'keydown'];
  const registro = new Map();   // id -> [função, criado em]
  let seq = 0;

  window.UI = window.UI || {};
  window.on = (tipo, fn) => {
    if (!TIPOS.includes(tipo) || typeof fn !== 'function') throw new Error('on(): evento ou função inválida');
    const id = 'h' + (++seq).toString(36);
    registro.set(id, [fn, Date.now()]);
    return `data-on-${tipo}="${id}"`;
  };

  const achar = id => {
    if (id.startsWith('UI:')) {
      const nome = id.slice(3);
      return Object.prototype.hasOwnProperty.call(window.UI, nome) ? window.UI[nome] : null;
    }
    const r = registro.get(id);
    return r ? r[0] : null;
  };

  for (const tipo of TIPOS) {
    const attr = 'data-on-' + tipo;
    document.addEventListener(tipo, ev => {
      let el = ev.target instanceof Element ? ev.target : ev.target && ev.target.parentElement;
      for (; el && el !== document.documentElement.parentNode; el = el.parentElement) {
        const id = el.getAttribute && el.getAttribute(attr);
        if (!id) continue;
        if (tipo === 'submit') ev.preventDefault();
        const fn = achar(id);
        if (fn) {
          const r = fn.call(el, ev, el);
          if (r === false) ev.preventDefault();
        }
        if (ev.cancelBubble) break;
      }
    });
  }

  /* telas que se redesenham a cada atualização criam handlers novos: os antigos (fora da página há mais de 1 min) saem */
  setInterval(() => {
    if (registro.size < 300) return;
    const vivos = new Set();
    for (const tipo of TIPOS)
      document.querySelectorAll(`[data-on-${tipo}]`).forEach(e => vivos.add(e.getAttribute('data-on-' + tipo)));
    const limite = Date.now() - 60000;
    for (const [id, [, criado]] of registro) if (criado < limite && !vivos.has(id)) registro.delete(id);
  }, 15000);
})();
