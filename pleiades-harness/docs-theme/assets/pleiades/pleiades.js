/*
 * Torna o título do cabeçalho um link para a raiz da documentação.
 *
 * No Material, quem leva para a home é o logo. Só que abaixo do breakpoint do
 * drawer ele é substituído pelo botão hambúrguer — e a janela de ajuda embutida
 * costuma estar justamente nessa faixa. Sem isto, ali não há volta para o início.
 *
 * Feito em JS, e não sobrescrevendo partials/header.html, de propósito: aquele
 * arquivo tem ~100 linhas e passaria a divergir do upstream a cada atualização do
 * Material. Aqui, se as classes mudarem, o título apenas deixa de ser clicável —
 * nada quebra.
 */
(() => {
  'use strict';

  const linkify = () => {
    const topic = document.querySelector('.md-header__topic');
    if (!topic) return;

    const label = topic.querySelector('.md-ellipsis');
    // Já processado (ou o Material mudou a estrutura e o alvo virou outra coisa).
    if (!label || label.closest('a')) return;

    // O href da home vem do próprio logo, que o Material já resolve corretamente
    // para a profundidade da página atual — inclusive com use_directory_urls: false.
    const logo = document.querySelector('.md-header a.md-logo');
    const href = logo && logo.getAttribute('href');
    if (!href) return;

    const a = document.createElement('a');
    a.href = href;
    a.className = 'pl-header-home';
    a.title = 'Início da documentação';
    label.parentNode.insertBefore(a, label);
    a.appendChild(label);
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', linkify, { once: true });
  } else {
    linkify();
  }
})();
