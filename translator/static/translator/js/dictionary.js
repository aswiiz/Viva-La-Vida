import { $ } from './common.js';
import { SIGNS, IMG } from './signs.js';
const cats = [...new Set(SIGNS.map(s => s.c))];
$('#dictList').innerHTML = `<p style="color:var(--mut);font-size:13px;margin:0 4px">${SIGNS.length} signs (A–Z), each with a phrase it adds to your sentence.</p>` +
  cats.map(c => `<div class="sec">${c}</div><div class="grid">` + SIGNS.filter(s => s.c === c).map(s =>
    `<div class="sc"><img class="simg" src="${IMG(s.id)}" alt="${s.n}"><div><b>${s.n}</b><span class="m">${s.m}</span></div><p>${s.how}</p></div>`).join('') + '</div>').join('');
