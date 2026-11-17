// Anonymized current own-card controls; existing reply-panel contract.
window.replyOpens = 0;
document.querySelector('[data-id="GROUP-A1"] .bubbleContent > .header').remove();
const owner = document.querySelector('[data-id="GROUP-A1"]');
owner.insertAdjacentHTML('afterbegin', '<div class="authorAvatar"><button class="header"><div class="avatarComposition"><div class="avatar"><div class="image-placeholder"><img class="avatarImage"></div></div></div></button></div>');
owner.querySelector('.bubbleContent').insertAdjacentHTML('afterbegin', '<div class="link"><button class="mark"><span class="author"><span class="name"><span class="text">QUOTE-OTHER</span></span></span><span class="text">Synthetic quotation</span></button></div>');
const day = document.querySelector('.item[data-index="99"] .capsuleSeparator');
const first = document.querySelector('[data-id="GROUP-A1"]').closest('.item');
first.prepend(day);
document.querySelector('.item[data-index="99"]').remove();
document.querySelector('.item[data-index="98"]').dataset.index = '99';
for (const card of document.querySelectorAll('.messageWrapper')) {
  const controls = document.createElement('div'); controls.className = 'messageControls';
  controls.innerHTML = '<button aria-label="Ответить"><svg><use href="#icon_reply_fill"></use></svg></button>';
  controls.firstChild.onclick = () => {
    window.replyOpens++;
    const panel = document.createElement('div'); panel.className = 'action';
    panel.innerHTML = '<span class="title"></span><span class="content"></span><button class="close"><svg><use href="#icon_cross"></use></svg></button>';
    panel.querySelector('.title').textContent = 'Ответ для ' + (window.hideReplyName ? '' : 'AUTHOR-A');
    panel.querySelector('.content').textContent = card.querySelector('.bubbleContent > .text')?.textContent || '';
    panel.querySelector('.close').onclick = () => panel.remove();
    document.querySelector('[data-testid="composer"]').prepend(panel);
  };
  card.append(controls);
}
